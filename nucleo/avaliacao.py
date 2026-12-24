"""Teste honesto: em cada etapa, as regras só conhecem os concursos anteriores."""

import secrets
import time
from math import comb

import numpy as np

from .config import Config
from .gerador import LIMITE_SEGUNDOS, Regras, iguais, sortear
from .sorteios import Base, mascaras


def avaliar(config: Config, base: Base, k: int = 7, etapas: int = 10, bloco: int = 100, jogos: int = 6000) -> dict:
    rng = np.random.default_rng(config.semente or secrets.randbelow(999_999_999) + 1)
    inicio = len(base) - etapas * bloco
    prazo = time.monotonic() + LIMITE_SEGUNDOS  # vale para o teste inteiro
    soma = {"gerador": np.zeros(4), "acaso": np.zeros(4)}  # quadras, quinas, prêmio relativo da quadra e da quina
    for e in range(etapas):
        a, b = inicio + e * bloco, inicio + (e + 1) * bloco
        r4, r5 = base.rateio4[a:b], base.rateio5[a:b]
        r4, r5 = r4 / np.median(r4[r4 > 0]), r5 / np.median(r5[r5 > 0])
        regras = Regras(config, base.ate(a), rng)
        regras.prazo = prazo
        listas = {"gerador": regras.aceitos(k, jogos), "acaso": sortear(rng, k, jogos * 3)[:jogos]}
        for nome, lista in listas.items():
            acertos = iguais(mascaras(lista), base.mascaras[a:b])
            n4, n5 = (acertos == 4).sum(axis=0), (acertos == 5).sum(axis=0)
            soma[nome] += [n4.sum(), n5.sum(), (n4 * r4).sum(), (n5 * r5).sum()]
    g, a = soma["gerador"], soma["acaso"]
    ganho = lambda i: float((g[i + 2] / g[i]) / (a[i + 2] / a[i]) - 1) if g[i] and a[i] else None
    total = etapas * bloco * jogos
    return {
        "concurso_inicial": inicio + 1, "concurso_final": len(base), "conferencias": total, "dezenas_por_jogo": k,
        "gerador": {"quadras": int(g[0]), "quinas": int(g[1])}, "acaso": {"quadras": int(a[0]), "quinas": int(a[1])},
        "quadras_esperadas": round(total * comb(k, 4) * comb(60 - k, 2) / comb(60, 6)),
        "ganho_premio_quadra": ganho(0), "ganho_premio_quina": ganho(1),
    }
