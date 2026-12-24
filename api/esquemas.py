from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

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
