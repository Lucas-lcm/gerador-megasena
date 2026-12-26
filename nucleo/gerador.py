"""Escolha dos jogos: filtros, popularidade e variedade entre os jogos."""

import secrets
import time
from math import comb

import numpy as np

from . import ErroGerador
from .config import Config
from .estatisticas import PAR_COLUNA, PAR_LINHA, pares_completos
from .popularidade import popularidade
from .sorteios import Base, mascaras

LIMITE_SEGUNDOS = 90
LOTE = 40_000


def iguais(a: np.ndarray, b: np.ndarray) -> np.ndarray:
    """Matriz com a quantidade de dezenas em comum entre cada jogo de a e cada jogo de b."""
    return np.bitwise_count(a[:, None] & b[None, :])


def sortear(rng: np.random.Generator, k: int, n: int) -> np.ndarray:
    """Cerca de n jogos ao acaso de k dezenas distintas, em ordem crescente."""
    j = np.sort(rng.integers(1, 61, size=(n, k)), axis=1)
    return j[(np.diff(j, axis=1) > 0).all(axis=1)]


def _progressoes() -> np.ndarray:
    pas = [range(a, a + 5 * r + 1, r) for r in range(1, 12) for a in range(1, 61 - 5 * r)]
    return mascaras(np.array([list(p) for p in pas] + [[1, 2, 4, 8, 16, 32]]))  # a última é a única PG possível


PROGRESSOES = _progressoes()


class Regras:
    def __init__(self, config: Config, base: Base, rng: np.random.Generator):
        self.c, self.base, self.rng = config, base, rng
        self.pop = popularidade(base)
        self.prazo = time.monotonic() + LIMITE_SEGUNDOS
        self._limites: dict[int, float] = {}

    def _limite(self, k: int) -> float:
        if k not in self._limites:
            notas = self.pop[sortear(self.rng, k, 60_000)].sum(axis=1)
            self._limites[k] = float(np.quantile(notas, self.c.percentual / 100))
        return self._limites[k]

    def filtrar(self, j: np.ndarray, c: Config | None = None) -> np.ndarray:
        """Devolve só os jogos que passam em todas as regras."""
        c, k = c or self.c, j.shape[1]
        if c.usar_popularidade:
            j = j[self.pop[j].sum(axis=1) <= self._limite(k)]
        ok = np.ones(len(j), dtype=bool)
        if c.usar_ate_31:
            ok &= (j <= 31).sum(axis=1) <= c.maximo_ate_31
        if c.usar_pares:
            pares = (j % 2 == 0).sum(axis=1)
            ok &= (pares >= c.minimo_pares) & (pares <= c.maximo_pares)
        if c.usar_soma:  # menor e maior soma possíveis entre todos os grupos de 6 do jogo
            ok &= (j[:, :6].sum(axis=1) >= c.soma_minima) & (j[:, -6:].sum(axis=1) <= c.soma_maxima)
        if c.usar_seguidos and c.maximo_seguidos < k:
            m = c.maximo_seguidos
            ok &= ~((j[:, m:] - j[:, :-m]) == m).any(axis=1)
        if c.usar_linhas_colunas:
            linha, coluna = (j - 1) // 10, (j - 1) % 10
            ok &= np.max([(linha == i).sum(axis=1) for i in range(6)], axis=0) <= c.maximo_por_linha
            ok &= np.max([(coluna == i).sum(axis=1) for i in range(10)], axis=0) <= c.maximo_por_coluna
        if c.usar_agrupamentos:
            ok &= (pares_completos(j, PAR_LINHA) == 0) & (pares_completos(j, PAR_COLUNA) == 0)
        j = j[ok]
        m = mascaras(j)
        ok = np.ones(len(j), dtype=bool)
        if c.bloquear_pa_pg:
            ok &= ~((m[:, None] & PROGRESSOES) == PROGRESSOES).any(axis=1)
        if c.bloquear_senas_e_quinas:
            ok &= ~(iguais(m, self.base.mascaras) >= 5).any(axis=1)
        return j[ok]

    def aceitos(self, k: int, n: int) -> np.ndarray:
        """n jogos aprovados de k dezenas."""
        partes, total, tentativas = [], 0, 0
        while total < n:
            novos = self.filtrar(sortear(self.rng, k, LOTE))
            tentativas += 1
            partes.append(novos)
            total += len(novos)
            if total == 0 and tentativas >= 12:
                raise ErroGerador(self._impasse(k))
            if time.monotonic() > self.prazo:
                raise ErroGerador("A geração demorou demais. Peça menos jogos, reduza os candidatos por jogo ou afrouxe os filtros.")
        return np.concatenate(partes)[:n]

    def _impasse(self, k: int) -> str:
        """Desliga um filtro por vez para dizer qual está travando a geração."""
        opcoes = {
            "popularidade": {"usar_popularidade": False}, "dezenas até 31": {"usar_ate_31": False}, "soma": {"usar_soma": False},
            "pares": {"usar_pares": False}, "números seguidos": {"usar_seguidos": False}, "linhas e colunas": {"usar_linhas_colunas": False},
            "senas e quinas já sorteadas": {"bloquear_senas_e_quinas": False}, "progressões (PA e PG)": {"bloquear_pa_pg": False},
            "agrupamentos do PHP": {"usar_agrupamentos": False},
        }
        amostra = sortear(self.rng, k, LOTE)
        ganho = {nome: len(self.filtrar(amostra, self.c.model_copy(update=m))) for nome, m in opcoes.items()}
        nome = max(ganho, key=ganho.get)
        inicio = f"Nenhum jogo de {k} dezenas atende às regras"
        if ganho[nome] == 0:
            return f"{inicio}. Há mais de um filtro apertado demais: volte aos valores originais e mude um de cada vez."
        return f"{inicio}. O filtro que mais trava é: {nome}. Afrouxe ou desligue esse filtro e tente de novo."


def previa(config: Config, base: Base) -> dict[int, float]:
    """Parte dos jogos ao acaso que passa nos filtros, para cada tamanho pedido."""
    rng = np.random.default_rng(1)  # fixo: a mesma configuração mostra sempre o mesmo número
    regras = Regras(config, base, rng)
    saida = {}
    for k, quantidade in config.lotes.items():
        if quantidade:
            amostra = sortear(rng, k, 3 * LOTE)
            saida[k] = len(regras.filtrar(amostra)) / len(amostra)
    return saida


def chance_de_premio(jogos: np.ndarray, rng: np.random.Generator, sorteios: int = 300_000) -> float:
    """Chance de pelo menos uma quadra em algum jogo, por simulação."""
    ganhou = total = 0
    lote = max(2_000, min(LOTE, 4_000_000 // len(jogos)))
    while total < sorteios:
        s = mascaras(sortear(rng, 6, lote))
        ganhou += int((iguais(s, jogos) >= 4).any(axis=1).sum())
        total += len(s)
    return ganhou / total


def gerar(config: Config, base: Base) -> dict:
    semente = config.semente or secrets.randbelow(999_999_999) + 1
    rng = np.random.default_rng(semente)
    regras = Regras(config, base, rng)
    jogos: list[list[int]] = []
    escolhidos = np.zeros(0, dtype=np.uint64)
    uso = np.zeros(61)
    quadras_total = 0
    for k, quantidade in config.lotes.items():
        for _ in range(quantidade):
            cand = regras.aceitos(k, config.candidatos)
            m = mascaras(cand)
            comum = iguais(m, escolhidos).astype(float)
            # repetição entre os jogos: conta todas as vezes e pesa mais quanto maior o grupo repetido
            custo = np.where(comum >= 2, 6.0 ** (comum - 2), 0).sum(axis=1) + 0.15 * uso[cand].sum(axis=1)
            quadras = (iguais(m, base.mascaras) == 4).sum(axis=1)
            i = int(np.argmin(custo + (0.2 * quadras if config.preferir_menos_quadras else 0)))
            jogos.append(cand[i].tolist())
            escolhidos = np.append(escolhidos, m[i])
            uso[cand[i]] += 1
            quadras_total += int(quadras[i])

    simples = sum(comb(len(j), 6) for j in jogos)
    chance = chance_de_premio(escolhidos, rng)
    pares = iguais(escolhidos, escolhidos)[np.triu_indices(len(jogos), 1)]
    return {
        "jogos": jogos,
        "resumo": {
            "quantidade": len(jogos),
            "custo": config.custo,
            "chance_premio": chance,
            "premio_1_em": round(1 / chance) if chance else None,
            "sena_1_em": round(comb(60, 6) / simples),
            "pares_com_em_comum": {str(n): int((pares == n).sum()) for n in (2, 3, 4, 5)},
            "quadras_anteriores_por_jogo": round(quadras_total / len(jogos), 2),
            "dezenas_nao_usadas": [d for d in range(1, 61) if uso[d] == 0],
            "ultimo_concurso": base.ultimo_concurso,
            "ultima_data": base.ultima_data,
            "semente": semente,
        },
    }
