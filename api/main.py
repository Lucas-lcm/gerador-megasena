"""API do gerador de jogos da Mega-Sena.

Sozinha:       uvicorn api.main:api
Com o front:   streamlit run app.py   (a API responde em /api)
"""

import json
import logging
import threading
from datetime import datetime
from typing import Annotated, Literal
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, FastAPI, File, HTTPException, Query, Request, UploadFile
from fastapi.responses import JSONResponse
from fastapi.security import OAuth2PasswordRequestForm
from sqlalchemy import delete, func, select, update
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.orm import Session

from nucleo import ErroGerador, modelo
from nucleo.avaliacao import avaliar
from nucleo.conferencia import conferir
from nucleo.config import Config
from nucleo.gerador import gerar, previa
from nucleo.recomendacao import recomendar
from nucleo.sorteios import ler_planilha

from . import banco
from .ajustes import RAIZ, AjusteAusente, ajuste
from .banco import Aposta, ModeloTreinado, Opcao, Preferencia, Sorteio, Usuario
from .esquemas import (ApostaCompleta, ApostaResumida, Conferencia, Conta, EdicaoAposta, EdicaoUsuario, EnderecoDocumento, JogoParaConferir, NovaAposta, NovaSenha, NovoUsuario, Opiniao, PedidoRecomendacao, PedidoTeste,
                       Previa, Recomendacao, SituacaoModelo, Sorteios, Token, UsuarioComSenha, UsuarioSaida, VersaoModelo)
from .seguranca import administrador, conta_atual, criar_hash, criar_token, entrar, senha_confere, senha_temporaria, usuario_atual

LIMITE_PLANILHA = 10 * 1024 * 1024
Banco = Annotated[Session, Depends(banco.sessao)]
Eu = Annotated[Usuario, Depends(usuario_atual)]
_calculo = threading.Lock()  # um cálculo pesado por vez: o servidor gratuito tem pouca memória

api = FastAPI(title="Gerador de jogos da Mega-Sena", version="2.2.0")
privado = APIRouter(dependencies=[Depends(usuario_atual)])
so_admin = APIRouter(dependencies=[Depends(administrador)])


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
def token(form: Annotated[OAuth2PasswordRequestForm, Depends()], s: Banco):
    """Troca usuário e senha por um token válido por 8 horas."""
    return entrar(s, form.username, form.password)


@api.get("/conta", response_model=Conta, tags=["acesso"])
def ver_conta(u: Annotated[Usuario, Depends(conta_atual)]):
    return u


@api.put("/conta/senha", response_model=Token, tags=["acesso"])
def trocar_senha(dados: NovaSenha, u: Annotated[Usuario, Depends(conta_atual)], s: Banco):
    """Troca a própria senha, encerra as outras sessões e devolve um token novo."""
    if u.principal:
        raise HTTPException(409, "A senha do administrador principal fica nos Secrets. Para trocar, rode criar_acesso.py.")
    if not senha_confere(u, dados.senha_atual):
        raise HTTPException(422, "A senha atual não confere.")
    if dados.senha_nova == dados.senha_atual or dados.senha_nova.strip().lower() == u.usuario:
        raise HTTPException(422, "Escolha uma senha diferente da atual e do nome de usuário.")
    u.senha_hash, u.trocar_senha = criar_hash(dados.senha_nova), False
    s.commit()
    return criar_token(u)


def _com_apostas(s: Session, u: Usuario, **extra) -> dict:
    total = s.scalar(select(func.count(Aposta.id)).where(Aposta.usuario_id == u.id))
    return {c: getattr(u, c) for c in ("id", "usuario", "admin", "principal", "trocar_senha", "ativo", "criado_em")} | {"apostas": total} | extra


def _outro_usuario(s: Session, id: int, eu: Usuario) -> Usuario:
    """Usuário que o administrador pode alterar: não o principal nem ele mesmo."""
    u = s.get(Usuario, id)
    if u is None:
        raise HTTPException(404, "Usuário não encontrado.")
    if u.principal:
        raise HTTPException(409, "O administrador principal não pode ser alterado por aqui.")
    if u.id == eu.id:
        raise HTTPException(409, "Peça a outro administrador para alterar a sua conta.")
    return u


@so_admin.get("/usuarios", response_model=list[UsuarioSaida], tags=["usuários"])
def listar_usuarios(s: Banco):
    totais = dict(s.execute(select(Aposta.usuario_id, func.count(Aposta.id)).group_by(Aposta.usuario_id)).all())
    return [UsuarioSaida.model_validate(u).model_copy(update={"apostas": totais.get(u.id, 0)}) for u in s.scalars(select(Usuario).order_by(Usuario.principal.desc(), Usuario.usuario))]


@so_admin.post("/usuarios", response_model=UsuarioComSenha, status_code=201, tags=["usuários"])
def criar_usuario(dados: NovoUsuario, s: Banco):
    """Cria a pessoa com uma senha temporária, mostrada só nesta resposta."""
    senha = senha_temporaria()
    u = Usuario(usuario=dados.usuario, senha_hash=criar_hash(senha), admin=dados.admin, principal=False, ativo=True, trocar_senha=True)
    s.add(u)
    try:
        s.commit()
    except IntegrityError:
        s.rollback()
        raise HTTPException(409, "Já existe um usuário com esse nome.") from None
    return _com_apostas(s, u, senha_temporaria=senha)


@so_admin.patch("/usuarios/{id}", response_model=UsuarioSaida, tags=["usuários"])
def editar_usuario(id: int, dados: EdicaoUsuario, s: Banco, eu: Eu):
    """Liga ou desliga o acesso e o papel de administrador. Vale na hora, mesmo para quem está conectado."""
    u = _outro_usuario(s, id, eu)
    for campo, valor in dados.model_dump(exclude_none=True).items():
        setattr(u, campo, valor)
    s.commit()
    return _com_apostas(s, u)


@so_admin.post("/usuarios/{id}/senha", response_model=UsuarioComSenha, tags=["usuários"])
def nova_senha_temporaria(id: int, s: Banco, eu: Eu):
    """Para quem esqueceu a senha: gera outra temporária e encerra as sessões da pessoa."""
    u, senha = _outro_usuario(s, id, eu), senha_temporaria()
    u.senha_hash, u.trocar_senha = criar_hash(senha), True
    s.commit()
    return _com_apostas(s, u, senha_temporaria=senha)


@so_admin.delete("/usuarios/{id}", status_code=204, tags=["usuários"])
def apagar_usuario(id: int, s: Banco, eu: Eu):
    """Só apaga quem não tem apostas salvas; para os demais, desative."""
    u = _outro_usuario(s, id, eu)
    if s.scalar(select(func.count(Aposta.id)).where(Aposta.usuario_id == u.id)):
        raise HTTPException(409, "Esta pessoa tem apostas salvas. Desative o acesso em vez de apagar.")
    s.execute(delete(Preferencia).where(Preferencia.id == u.id))
    s.delete(u)
    s.commit()


def _buscar(s: Session, id: int, eu: Usuario) -> Aposta:
    aposta = s.get(Aposta, id)
    if aposta is None or aposta.usuario_id != eu.id:  # a de outra pessoa aparece como inexistente
        raise HTTPException(404, "Aposta não encontrada.")
    return aposta


def _config_salva(s: Session, eu: Usuario) -> Config:
    p = s.get(Preferencia, eu.id)
    return Config(**p.config) if p else Config()


@privado.get("/configuracao", response_model=Config, tags=["configuração"])
def ver_configuracao(s: Banco, eu: Eu):
    """Configuração salva, ou a original se nada foi salvo."""
    return _config_salva(s, eu)


@privado.put("/configuracao", response_model=Config, tags=["configuração"])
def salvar_configuracao(config: Config, s: Banco, eu: Eu):
    s.merge(Preferencia(id=eu.id, config=config.model_dump()))
    s.commit()
    return config


@privado.delete("/configuracao", response_model=Config, tags=["configuração"])
def restaurar_configuracao(s: Banco, eu: Eu):
    """Volta aos valores originais."""
    if p := s.get(Preferencia, eu.id):
        s.delete(p)
        s.commit()
    return Config()


@privado.post("/configuracao/previa", response_model=Previa, tags=["configuração"])
def ver_previa(config: Config, s: Banco):
    """Mostra quanto os filtros apertam, sem gerar nem salvar nada."""
    return {"aprovacao": previa(config, banco.base_atual(s))}


@privado.post("/recomendacao", response_model=Recomendacao, tags=["recomendação"])
def sugerir(pedido: PedidoRecomendacao, s: Banco, eu: Eu):
    """Sugere como dividir o orçamento. Usa os filtros salvos e não gera nem salva nada."""
    base, config = banco.base_atual(s), _config_salva(s, eu)
    s.commit()  # devolve a conexão: o cálculo pode demorar e há poucas
    with _calculo:
        return recomendar(pedido.orcamento, pedido.concurso, pedido.maximo_jogos, config, base)


@privado.post("/apostas", response_model=ApostaCompleta, status_code=201, tags=["apostas"])
def criar(dados: NovaAposta, s: Banco, eu: Eu):
    """Gera os jogos com as regras pedidas e guarda o resultado."""
    base, config = banco.base_atual(s), dados.config or _config_salva(s, eu)
    s.commit()  # devolve a conexão: o cálculo pode demorar e há poucas
    with _calculo:
        r = gerar(config, base)
    nome = dados.nome.strip() or f"Jogos de {datetime.now(ZoneInfo('America/Sao_Paulo')):%d/%m/%Y %H:%M}"
    aposta = Aposta(usuario_id=eu.id, nome=nome, observacao=dados.observacao.strip(), registrada=False, config=config.model_dump(), jogos=r["jogos"], resumo=r["resumo"])
    s.add(aposta)
    s.commit()
    return aposta


@privado.get("/apostas", response_model=list[ApostaResumida], tags=["apostas"])
def listar(s: Banco, eu: Eu, limite: Annotated[int, Query(ge=1, le=200)] = 50, pular: Annotated[int, Query(ge=0)] = 0):
    return s.scalars(select(Aposta).where(Aposta.usuario_id == eu.id).order_by(Aposta.id.desc()).limit(limite).offset(pular)).all()


@privado.get("/apostas/{id}", response_model=ApostaCompleta, tags=["apostas"])
def ver(id: int, s: Banco, eu: Eu):
    return _buscar(s, id, eu)


@privado.patch("/apostas/{id}", response_model=ApostaCompleta, tags=["apostas"])
def editar(id: int, dados: EdicaoAposta, s: Banco, eu: Eu):
    aposta = _buscar(s, id, eu)
    for campo, valor in dados.model_dump(exclude_none=True).items():
        setattr(aposta, campo, valor.strip() if isinstance(valor, str) else valor)
    if not aposta.nome:
        raise HTTPException(422, "O nome não pode ficar em branco.")
    s.commit()
    return aposta


@privado.delete("/apostas/{id}", status_code=204, tags=["apostas"])
def apagar(id: int, s: Banco, eu: Eu):
    s.delete(_buscar(s, id, eu))
    s.commit()


def _versao(id: int, ativo: bool, dados: dict) -> dict:
    return {"id": id, "ativo": ativo, **{c: dados[c] for c in ("criado_em", "ultimo_concurso", "concursos", "avaliacao")}}


def _modelo_em_uso(s: Session) -> tuple[int, dict]:
    m = s.scalar(select(ModeloTreinado).where(ModeloTreinado.ativo))
    return (m.id, m.dados) if m else (0, modelo.original())


@privado.get("/apostas/{id}/opiniao", response_model=Opiniao, tags=["modelo"])
def opiniao(id: int, s: Banco, eu: Eu, concurso: Literal["virada", "comum"] = "comum"):
    """O que o modelo acha de cada jogo da aposta. Não muda nem salva nada."""
    jogos, base, (_, em_uso) = _buscar(s, id, eu).jogos, banco.base_atual(s), _modelo_em_uso(s)
    s.commit()
    with _calculo:
        return modelo.opinar(em_uso, base, jogos, concurso)


@privado.post("/jogos/conferencia", response_model=Conferencia, tags=["jogos"])
def conferir_jogo(pedido: JogoParaConferir, s: Banco, eu: Eu):
    """Como um jogo qualquer teria ido nos concursos passados e o que o modelo acha dele. Não salva nada."""
    base, config, (_, em_uso) = banco.base_atual(s), _config_salva(s, eu), _modelo_em_uso(s)
    s.commit()
    with _calculo:
        r = modelo.opinar(em_uso, base, [pedido.dezenas], pedido.concurso)
        return {**conferir(pedido.dezenas, config, base), "opiniao": r["jogos"][0], "ao_acaso": r["ao_acaso"]}


def _documento(s: Session) -> str:
    o = s.get(Opcao, "documento_modelo")
    return o.valor if o else ajuste("DOCUMENTO_MODELO", "")


@so_admin.put("/modelo/documento", response_model=EnderecoDocumento, tags=["modelo"])
def definir_documento(dados: EnderecoDocumento, s: Banco):
    """Guarda o endereço do PDF com a comparação dos modelos."""
    s.merge(Opcao(chave="documento_modelo", valor=dados.endereco))
    s.commit()
    return dados


_acompanhado: dict[tuple, dict | None] = {}


@privado.get("/modelo", response_model=SituacaoModelo, tags=["modelo"])
def ver_modelo(s: Banco):
    """Qual modelo está em uso, como foi nos testes e por que foi escolhido."""
    base, (id, em_uso), documento = banco.base_atual(s), _modelo_em_uso(s), _documento(s)
    s.commit()
    chave = (em_uso["criado_em"], base.ultimo_concurso)
    if chave not in _acompanhado:
        with _calculo:
            novos = modelo.acompanhar(em_uso, base)
        _acompanhado.clear()
        _acompanhado[chave] = novos
    return {**_versao(id, True, em_uso), "base_ate": base.ultimo_concurso, "concursos_novos": _acompanhado.get(chave), "documento": documento,
            "estudo": json.loads((RAIZ / "dados" / "estudo.json").read_text(encoding="utf-8"))}


@so_admin.get("/modelo/versoes", response_model=list[VersaoModelo], tags=["modelo"])
def listar_versoes(s: Banco):
    em_uso, _ = _modelo_em_uso(s)
    treinadas = [_versao(m.id, m.ativo, m.dados) for m in s.scalars(select(ModeloTreinado).order_by(ModeloTreinado.id.desc()))]
    return [*treinadas, _versao(0, em_uso == 0, modelo.original())]


@so_admin.post("/modelo/versoes", response_model=VersaoModelo, status_code=201, tags=["modelo"])
def treinar_modelo(s: Banco):
    """Treina uma versão com a base atual. Ela só passa a valer quando um administrador a ativa."""
    base = banco.base_atual(s)
    treinados = [modelo.original()["ultimo_concurso"], *(m.dados["ultimo_concurso"] for m in s.scalars(select(ModeloTreinado)))]
    s.commit()
    if base.ultimo_concurso in treinados:
        raise HTTPException(409, f"Já existe uma versão treinada até o concurso {base.ultimo_concurso}. Atualize os sorteios antes de treinar outra.")
    with _calculo:
        dados = modelo.treinar(base)
    m = ModeloTreinado(ativo=False, dados=dados)
    s.add(m)
    s.commit()
    return _versao(m.id, False, dados)


@so_admin.put("/modelo/versoes/{id}", response_model=VersaoModelo, tags=["modelo"])
def ativar_versao(id: int, s: Banco):
    """Escolhe a versão em uso. O id 0 volta ao modelo que veio com o app."""
    m = s.get(ModeloTreinado, id) if id else None
    if id and m is None:
        raise HTTPException(404, "Versão não encontrada.")
    s.execute(update(ModeloTreinado).values(ativo=False))
    if m:
        m.ativo = True
    s.commit()
    return _versao(id, True, m.dados if m else modelo.original())


def _sorteios(s: Session, limite: int) -> dict:
    ultimos = s.scalars(select(Sorteio).order_by(Sorteio.concurso.desc()).limit(limite)).all()
    return {"total": banco.ultimo_concurso(s),
            "ultimos": [{"concurso": x.concurso, "data": x.data, "dezenas": sorted([x.b1, x.b2, x.b3, x.b4, x.b5, x.b6])} for x in ultimos]}


@privado.get("/sorteios", response_model=Sorteios, tags=["sorteios"])
def ver_sorteios(s: Banco, limite: Annotated[int, Query(ge=1, le=100)] = 10):
    return _sorteios(s, limite)


@so_admin.put("/sorteios", response_model=Sorteios, tags=["sorteios"])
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
def testar(pedido: PedidoTeste, s: Banco, eu: Eu):
    """Compara o método com jogos ao acaso nos últimos 1.000 concursos, sem usar informação do futuro."""
    base, config = banco.base_atual(s), pedido.config or _config_salva(s, eu)
    s.commit()
    with _calculo:
        return avaliar(config, base, pedido.dezenas_por_jogo)


api.include_router(privado)
api.include_router(so_admin)
