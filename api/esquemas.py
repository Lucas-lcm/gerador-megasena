import re
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from nucleo.config import Config


class Token(BaseModel):
    access_token: str
    token_type: str
    expires_in: int


class NovaAposta(BaseModel):
    model_config = ConfigDict(extra="forbid")
    nome: str = Field("", max_length=80, description="Em branco, a API cria um nome com a data")
    observacao: str = Field("", max_length=2000)
    config: Config | None = Field(None, description="Em branco, usa a configuração salva")


class EdicaoAposta(BaseModel):
    """Os jogos não mudam depois de gerados; só a identificação."""

    model_config = ConfigDict(extra="forbid")
    nome: str | None = Field(None, min_length=1, max_length=80)
    observacao: str | None = Field(None, max_length=2000)
    registrada: bool | None = Field(None, description="Já foi apostada na Caixa")


class ApostaResumida(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    nome: str
    observacao: str
    registrada: bool
    resumo: dict
    criado_em: datetime
    atualizado_em: datetime


class ApostaCompleta(ApostaResumida):
    config: dict
    jogos: list[list[int]]


class SorteioSaida(BaseModel):
    concurso: int
    data: str
    dezenas: list[int]


class Sorteios(BaseModel):
    total: int
    ultimos: list[SorteioSaida]


class PedidoTeste(BaseModel):
    model_config = ConfigDict(extra="forbid")
    config: Config | None = Field(None, description="Em branco, usa a configuração salva")
    dezenas_por_jogo: int = Field(7, ge=6, le=8)


class Previa(BaseModel):
    aprovacao: dict[int, float] = Field(description="Dezenas por jogo: parte dos jogos ao acaso que passa nos filtros")


class PedidoRecomendacao(BaseModel):
    model_config = ConfigDict(extra="forbid")
    orcamento: int = Field(ge=6, le=100_000, description="Em reais")
    concurso: Literal["virada", "comum"] = "virada"
    maximo_jogos: int = Field(200, ge=1, le=500, description="Quantos jogos a pessoa aceita registrar")


class Opcao(BaseModel):
    objetivos: list[Literal["equilibrio", "frequencia", "recuperar"]]
    lotes: dict[int, int] = Field(description="Dezenas por jogo: quantidade de jogos")
    quantidade: int
    custo: int
    chance_premio: float
    chance_recuperar: float
    sena_1_em: int
    retorno_medio: float = Field(description="Média devolvida em quadras e quinas, em reais")
    quadra_minima: float | None = Field(description="Abaixo deste valor da quadra, 4 acertos no maior jogo não cobrem o gasto")


class Recomendacao(BaseModel):
    concurso: str
    orcamento: int
    premio_quadra: float
    premio_quina: float
    origem_dos_premios: str
    tamanhos_sem_jogos: list[int] = Field(description="Tamanhos que os filtros salvos inviabilizam")
    opcoes: list[Opcao]


class OpiniaoMedia(BaseModel):
    menos_gente_quadra: float = Field(description="Se o jogo for sorteado: chance de a quadra ter menos ganhadores que o normal da época")
    menos_gente_quina: float
    ganhadores_quadra: float = Field(description="Se o jogo for sorteado: ganhadores da quadra por milhão de reais apostado")
    ganhadores_quina: float
    premio_quadra: float = Field(description="Quanto a quadra tende a pagar quando o jogo faz 4 acertos, em reais")
    premio_quina: float


class OpiniaoJogo(OpiniaoMedia):
    melhor_que: float = Field(description="Parte dos jogos ao acaso que o modelo acha mais disputados que este")


class Opiniao(BaseModel):
    concurso: Literal["virada", "comum"]
    ultimo_concurso: int
    jogos: list[OpiniaoJogo] = Field(description="Na mesma ordem dos jogos da aposta")
    ao_acaso: OpiniaoMedia = Field(description="Média de 3.000 jogos ao acaso, para comparar")


class JogoParaConferir(BaseModel):
    model_config = ConfigDict(extra="forbid")
    dezenas: list[int] = Field(description="De 6 a 20 dezenas diferentes, de 1 a 60")
    concurso: Literal["virada", "comum"] = "comum"

    @field_validator("dezenas")
    @classmethod
    def _dezenas(cls, v: list[int]) -> list[int]:
        if fora := [d for d in v if not 1 <= d <= 60]:
            raise ValueError(f"As dezenas vão de 01 a 60. Confira: {', '.join(map(str, fora))}.")
        if repetidas := sorted({d for d in v if v.count(d) > 1}):
            raise ValueError(f"Há dezena repetida: {', '.join(f'{d:02d}' for d in repetidas)}.")
        if not 6 <= len(v) <= 20:
            raise ValueError(f"Um jogo tem de 6 a 20 dezenas. Você informou {len(v)}.")
        return sorted(v)


class Faixa(BaseModel):
    acertos: int
    vezes: int
    esperado: float = Field(description="Média de um jogo qualquer com a mesma quantidade de dezenas")


class ConcursoPremiado(BaseModel):
    concurso: int
    data: str
    sorteadas: list[int]
    acertos: int
    premio: float = Field(description="Em valores da época")


class Conferencia(BaseModel):
    dezenas: list[int]
    preco: int
    concursos: int
    sena_1_em: int
    faixas: list[Faixa]
    premiados: list[ConcursoPremiado]
    reprovado_em: list[str] = Field(description="Filtros ligados na sua configuração em que o jogo não passa")
    opiniao: OpiniaoJogo
    ao_acaso: OpiniaoMedia


class EnderecoDocumento(BaseModel):
    model_config = ConfigDict(extra="forbid")
    endereco: str = Field(max_length=500, description="Em branco, tira o link")

    @field_validator("endereco")
    @classmethod
    def _endereco(cls, v: str) -> str:
        v = v.strip()
        if v and not re.fullmatch(r"https://[^\s/]+\.[^\s/]+(/\S*)?", v):
            raise ValueError("O endereço precisa começar com https:// e não pode ter espaços.")
        return v


class VersaoModelo(BaseModel):
    id: int = Field(description="0 é o modelo que veio com o app")
    ativo: bool
    criado_em: datetime
    ultimo_concurso: int
    concursos: int
    avaliacao: dict


class SituacaoModelo(VersaoModelo):
    base_ate: int = Field(description="Último concurso da base de sorteios")
    concursos_novos: dict | None = Field(description="Desempenho nos concursos posteriores ao treino; precisa de 30")
    estudo: dict = Field(description="Comparação dos algoritmos que levou à escolha")
    documento: str = Field(description="Endereço do documento completo, se configurado")


class Conta(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    usuario: str
    admin: bool
    principal: bool
    trocar_senha: bool


class NovaSenha(BaseModel):
    model_config = ConfigDict(extra="forbid")
    senha_atual: str = Field(max_length=200)
    senha_nova: str = Field(min_length=10, max_length=200)


class NovoUsuario(BaseModel):
    model_config = ConfigDict(extra="forbid")
    usuario: str
    admin: bool = False

    @field_validator("usuario")
    @classmethod
    def _nome(cls, v: str) -> str:
        v = v.strip().lower()
        if not re.fullmatch(r"[a-z0-9._@-]{3,60}", v):
            raise ValueError("O usuário deve ter de 3 a 60 caracteres: letras sem acento, números, ponto, hífen, _ ou @.")
        return v


class EdicaoUsuario(BaseModel):
    model_config = ConfigDict(extra="forbid")
    admin: bool | None = None
    ativo: bool | None = None


class UsuarioSaida(Conta):
    ativo: bool
    criado_em: datetime
    apostas: int = 0


class UsuarioComSenha(UsuarioSaida):
    senha_temporaria: str = Field(description="Aparece só nesta resposta; a pessoa troca no primeiro acesso")
