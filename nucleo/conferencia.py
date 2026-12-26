"""Confere um jogo digitado: como ele teria ido nos concursos passados e em quais filtros ele não passa."""

from datetime import date
from math import comb

import numpy as np

from .config import Config
from .gerador import Regras, iguais
from .recomendacao import Premios, chance, valor
from .sorteios import Base, mascaras

FILTROS = ("usar_popularidade", "bloquear_senas_e_quinas", "bloquear_pa_pg", "usar_seguidos", "usar_ate_31", "usar_soma", "usar_pares", "usar_linhas_colunas", "usar_agrupamentos")


def _premio(base: Base, i: int, k: int, acertos: int) -> float:
    """O que o jogo teria recebido no concurso, em valores da época."""
    total = valor(k, min(acertos, 5), Premios(base.rateio4[i], base.rateio5[i], "")) if acertos < 6 else 0.0
    if acertos == 6:
        pote = base.ganhadores6[i] * base.rateio6[i] or base.acumulado6[i]
        total = pote / (base.ganhadores6[i] + 1) + 6 * (k - 6) * base.rateio5[i] + 15 * comb(k - 6, 2) * base.rateio4[i]  # a sena teria mais um ganhador
    return float(total)


def conferir(dezenas: list[int], config: Config, base: Base) -> dict:
    jogo = np.array([sorted(dezenas)])
    k, n = jogo.shape[1], len(base)
    acertos = iguais(mascaras(jogo), base.mascaras)[0]
    premiados = np.flatnonzero(acertos >= 4)[::-1]
    regras = Regras(config, base, np.random.default_rng(1))
    desligados = {f: False for f in FILTROS}
    reprovado = [f for f in FILTROS if getattr(config, f) and not len(regras.filtrar(jogo, config.model_copy(update={**desligados, f: True})))]
    return {
        "dezenas": jogo[0].tolist(), "preco": comb(k, 6) * 6, "concursos": n, "sena_1_em": round(comb(60, 6) / comb(k, 6)),
        "faixas": [{"acertos": a, "vezes": int((acertos == a).sum()), "esperado": n * chance(k, a)} for a in (6, 5, 4, 3)],
        "premiados": [{"concurso": int(i) + 1, "data": date.fromordinal(int(base.datas[i])).strftime("%d/%m/%Y"), "sorteadas": sorted(base.dezenas[i].tolist()), "acertos": int(acertos[i]),
                       "premio": _premio(base, i, k, int(acertos[i]))} for i in premiados],
        "reprovado_em": reprovado,
    }
