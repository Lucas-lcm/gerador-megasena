from math import comb

from pydantic import BaseModel, ConfigDict, Field, model_validator

PRECO_SIMPLES = 6
PRECOS = {k: comb(k, 6) * PRECO_SIMPLES for k in range(6, 11)}  # 11 dezenas já custam R$ 2.772
MAXIMO_JOGOS = 500
LIMITES = {6: 500, 7: 200, 8: 50, 9: 50, 10: 50}  # jogos de cada tamanho por geração


class Config(BaseModel):
    """Tudo o que se pode ajustar em uma geração."""

    model_config = ConfigDict(extra="forbid")

    jogos_de_6: int = Field(0, ge=0, le=500)
    jogos_de_7: int = Field(28, ge=0, le=200)
    jogos_de_8: int = Field(0, ge=0, le=50)
    jogos_de_9: int = Field(0, ge=0, le=50)
    jogos_de_10: int = Field(0, ge=0, le=50)
    orcamento_maximo: int = Field(1200, ge=6, le=1_000_000, description="Em reais")

    usar_popularidade: bool = Field(True, description="Prefere dezenas menos apostadas")
    percentual: int = Field(15, ge=5, le=100, description="Aceita só os X% de jogos menos populares")

    bloquear_senas_e_quinas: bool = Field(True, description="Recusa jogo com sena ou quina já sorteada")
    preferir_menos_quadras: bool = Field(True, description="Desempata pelo menor número de quadras já sorteadas")

    bloquear_pa_pg: bool = True
    usar_seguidos: bool = True
    maximo_seguidos: int = Field(3, ge=1, le=9)
    usar_ate_31: bool = Field(True, description="Limita as dezenas de 01 a 31 (jogos com cara de data)")
    maximo_ate_31: int = Field(4, ge=0, le=10)

    usar_soma: bool = Field(True, description="Confere a soma em todos os grupos de 6 dezenas do jogo")
    soma_minima: int = Field(100, ge=21, le=345)
    soma_maxima: int = Field(285, ge=21, le=345)
    usar_pares: bool = True
    minimo_pares: int = Field(2, ge=0, le=10)
    maximo_pares: int = Field(5, ge=0, le=10)
    usar_linhas_colunas: bool = True
    maximo_por_linha: int = Field(3, ge=1, le=10)
    maximo_por_coluna: int = Field(3, ge=1, le=6)
    usar_agrupamentos: bool = Field(True, description="Regra do gerador em PHP: no máximo uma dezena de cada par (01-03, 05-07... e 01-60, 02-59...)")

    candidatos: int = Field(400, ge=10, le=2000, description="Candidatos avaliados por jogo escolhido")
    semente: int = Field(0, ge=0, le=999_999_999, description="0 = jogos diferentes a cada vez")

    @property
    def lotes(self) -> dict[int, int]:
        return {k: getattr(self, f"jogos_de_{k}") for k in sorted(PRECOS, reverse=True)}

    @property
    def custo(self) -> int:
        return sum(q * PRECOS[k] for k, q in self.lotes.items())

    @model_validator(mode="after")
    def _coerencia(self):
        total = sum(self.lotes.values())
        if total == 0:
            raise ValueError("Peça pelo menos um jogo.")
        if total > MAXIMO_JOGOS:
            raise ValueError(f"O máximo é {MAXIMO_JOGOS} jogos por geração.")
        if self.custo > self.orcamento_maximo:
            raise ValueError(f"Os jogos custam R$ {self.custo}, acima do orçamento de R$ {self.orcamento_maximo}.")
        if self.soma_minima > self.soma_maxima:
            raise ValueError("A soma mínima está maior que a máxima.")
        if self.minimo_pares > self.maximo_pares:
            raise ValueError("O mínimo de pares está maior que o máximo.")
        return self
