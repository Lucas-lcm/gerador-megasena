"""API do gerador de jogos da Mega-Sena.

Sozinha:       uvicorn api.main:api
Com o front:   streamlit run app.py   (a API responde em /api)
"""

import logging
import threading
from datetime import datetime
from typing import Annotated
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, FastAPI, File, HTTPException, Query, Request, UploadFile
from fastapi.responses import JSONResponse
from fastapi.security import OAuth2PasswordRequestForm
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from nucleo import ErroGerador
from nucleo.avaliacao import avaliar
from nucleo.config import Config
from nucleo.gerador import gerar, previa
from nucleo.recomendacao import recomendar
from nucleo.sorteios import ler_planilha

from . import banco
from .ajustes import AjusteAusente
from .banco import Aposta, Preferencia, Sorteio
from .esquemas import ApostaCompleta, ApostaResumida, EdicaoAposta, NovaAposta, PedidoRecomendacao, PedidoTeste, Previa, Recomendacao, Sorteios, Token
from .seguranca import entrar, usuario_atual

LIMITE_PLANILHA = 10 * 1024 * 1024
Banco = Annotated[Session, Depends(banco.sessao)]
_calculo = threading.Lock()  # um cálculo pesado por vez: o servidor gratuito tem pouca memória

api = FastAPI(title="Gerador de jogos da Mega-Sena", version="1.0.0")
privado = APIRouter(dependencies=[Depends(usuario_atual)])


@api.exception_handler(ErroGerador)
def _erro_gerador(_: Request, e: ErroGerador):
    return JSONResponse({"detail": str(e)}, status_code=422)


@api.exception_handler(AjusteAusente)
def _erro_ajuste(_: Request, e: AjusteAusente):
    return JSONResponse({"detail": str(e)}, status_code=503)


@api.exception_handler(SQLAlchemyError)
def _erro_banco(_: Request, e: SQLAlchemyError):
    logging.getLogger("uvicorn.error").error("Falha no banco: %s", type(e).__name__, exc_info=e)
    return JSONResponse({"detail": banco.explicar(e)}, status_code=503)


@api.get("/saude", tags=["sistema"])
def saude():
    return {"status": "ok"}


@api.post("/auth/token", response_model=Token, tags=["acesso"])
def token(form: Annotated[OAuth2PasswordRequestForm, Depends()]):
    """Troca usuário e senha por um token válido por 8 horas."""
    return entrar(form.username, form.password)


def _buscar(s: Session, id: int) -> Aposta:
    aposta = s.get(Aposta, id)
    if aposta is None:
        raise HTTPException(404, "Aposta não encontrada.")
    return aposta


def _config_salva(s: Session) -> Config:
    p = s.get(Preferencia, 1)
    return Config(**p.config) if p else Config()


@privado.get("/configuracao", response_model=Config, tags=["configuração"])
def ver_configuracao(s: Banco):
    """Configuração salva, ou a original se nada foi salvo."""
    return _config_salva(s)


@privado.put("/configuracao", response_model=Config, tags=["configuração"])
def salvar_configuracao(config: Config, s: Banco):
    s.merge(Preferencia(id=1, config=config.model_dump()))
    s.commit()
    return config


@privado.delete("/configuracao", response_model=Config, tags=["configuração"])
def restaurar_configuracao(s: Banco):
    """Volta aos valores originais."""
    if p := s.get(Preferencia, 1):
        s.delete(p)
        s.commit()
    return Config()


@privado.post("/configuracao/previa", response_model=Previa, tags=["configuração"])
def ver_previa(config: Config, s: Banco):
    """Mostra quanto os filtros apertam, sem gerar nem salvar nada."""
    return {"aprovacao": previa(config, banco.base_atual(s))}


@privado.post("/recomendacao", response_model=Recomendacao, tags=["recomendação"])
def sugerir(pedido: PedidoRecomendacao, s: Banco):
    """Sugere como dividir o orçamento. Usa os filtros salvos e não gera nem salva nada."""
    base, config = banco.base_atual(s), _config_salva(s)
    with _calculo:
        return recomendar(pedido.orcamento, pedido.concurso, pedido.maximo_jogos, config, base)


@privado.post("/apostas", response_model=ApostaCompleta, status_code=201, tags=["apostas"])
def criar(dados: NovaAposta, s: Banco):
    """Gera os jogos com as regras pedidas e guarda o resultado."""
    base, config = banco.base_atual(s), dados.config or _config_salva(s)
    with _calculo:
        r = gerar(config, base)
    nome = dados.nome.strip() or f"Jogos de {datetime.now(ZoneInfo('America/Sao_Paulo')):%d/%m/%Y %H:%M}"
    aposta = Aposta(nome=nome, observacao=dados.observacao.strip(), registrada=False, config=config.model_dump(), jogos=r["jogos"], resumo=r["resumo"])
    s.add(aposta)
    s.commit()
    return aposta


@privado.get("/apostas", response_model=list[ApostaResumida], tags=["apostas"])
def listar(s: Banco, limite: Annotated[int, Query(ge=1, le=200)] = 50, pular: Annotated[int, Query(ge=0)] = 0):
    return s.scalars(select(Aposta).order_by(Aposta.id.desc()).limit(limite).offset(pular)).all()


@privado.get("/apostas/{id}", response_model=ApostaCompleta, tags=["apostas"])
def ver(id: int, s: Banco):
    return _buscar(s, id)


@privado.patch("/apostas/{id}", response_model=ApostaCompleta, tags=["apostas"])
def editar(id: int, dados: EdicaoAposta, s: Banco):
    aposta = _buscar(s, id)
    for campo, valor in dados.model_dump(exclude_none=True).items():
        setattr(aposta, campo, valor.strip() if isinstance(valor, str) else valor)
    if not aposta.nome:
        raise HTTPException(422, "O nome não pode ficar em branco.")
    s.commit()
    return aposta


@privado.delete("/apostas/{id}", status_code=204, tags=["apostas"])
def apagar(id: int, s: Banco):
    s.delete(_buscar(s, id))
    s.commit()


def _sorteios(s: Session, limite: int) -> dict:
    ultimos = s.scalars(select(Sorteio).order_by(Sorteio.concurso.desc()).limit(limite)).all()
    return {"total": banco.ultimo_concurso(s),
            "ultimos": [{"concurso": x.concurso, "data": x.data, "dezenas": sorted([x.b1, x.b2, x.b3, x.b4, x.b5, x.b6])} for x in ultimos]}


@privado.get("/sorteios", response_model=Sorteios, tags=["sorteios"])
def ver_sorteios(s: Banco, limite: Annotated[int, Query(ge=1, le=100)] = 10):
    return _sorteios(s, limite)


@privado.put("/sorteios", response_model=Sorteios, tags=["sorteios"])
def atualizar_sorteios(s: Banco, planilha: Annotated[UploadFile, File(description="Mega-Sena.xlsx baixada da Caixa")]):
    """Troca a base pela planilha da Caixa. Se a planilha tiver problema, nada muda."""
    conteudo = planilha.file.read(LIMITE_PLANILHA + 1)
    if len(conteudo) > LIMITE_PLANILHA:
        raise HTTPException(413, "A planilha passa de 10 MB.")
    linhas = ler_planilha(conteudo)
    atual = banco.ultimo_concurso(s)
    if len(linhas) < atual:
        raise ErroGerador(f"A planilha vai até o concurso {len(linhas)}, mas a base já está no {atual}. Nada foi alterado.")
    banco.gravar_sorteios(s, linhas)
    s.commit()
    banco.esquecer_base()
    return _sorteios(s, 10)


@privado.post("/testes", tags=["teste"])
def testar(pedido: PedidoTeste, s: Banco):
    """Compara o método com jogos ao acaso nos últimos 1.000 concursos, sem usar informação do futuro."""
    base, config = banco.base_atual(s), pedido.config or _config_salva(s)
    with _calculo:
        return avaliar(config, base, pedido.dezenas_por_jogo)


api.include_router(privado)
