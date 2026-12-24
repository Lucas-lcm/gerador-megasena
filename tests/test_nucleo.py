from itertools import combinations

import numpy as np
import pytest

from api.banco import CSV
from nucleo import ErroGerador
from nucleo.config import Config
from nucleo.gerador import PROGRESSOES, Regras, gerar, iguais
from nucleo.popularidade import popularidade
from nucleo.sorteios import ler_csv, mascaras, montar_base, validar


@pytest.fixture(scope="module")
def base():
    return montar_base(ler_csv(CSV))


@pytest.mark.parametrize("quantos", [dict(jogos_de_7=28), dict(jogos_de_7=14, jogos_de_6=98), dict(jogos_de_7=0, jogos_de_8=7), dict(jogos_de_7=0, jogos_de_9=2), dict(jogos_de_7=0, jogos_de_10=1, orcamento_maximo=1500)])
def test_jogos_respeitam_as_regras(base, quantos):
    c = Config(**quantos)
    r = gerar(c, base)
    assert sorted(map(len, r["jogos"])) == sorted(k for k, q in c.lotes.items() for _ in range(q))
    assert len({tuple(j) for j in r["jogos"]}) == len(r["jogos"])
    sorteados = [set(s) for s in base.dezenas.tolist()]
    pas = [set(range(a, a + 5 * p + 1, p)) for p in range(1, 12) for a in range(1, 61 - 5 * p)] + [{1, 2, 4, 8, 16, 32}]
    for j in r["jogos"]:
        d = set(j)
        assert len(d) == len(j) and min(j) >= 1 and max(j) <= 60 and j == sorted(j)
        assert max(len(d & s) for s in sorteados) <= 4
        assert not any(p <= d for p in pas)
        assert all(c.soma_minima <= sum(g) <= c.soma_maxima for g in combinations(j, 6))
        assert c.minimo_pares <= sum(x % 2 == 0 for x in j) <= c.maximo_pares
        assert sum(x <= 31 for x in j) <= c.maximo_ate_31
        assert not any({x, x + 1, x + 2, x + 3} <= d for x in j)
        assert max(sum((x - 1) // 10 == i for x in j) for i in range(6)) <= c.maximo_por_linha
        assert max(sum((x - 1) % 10 == i for x in j) for i in range(10)) <= c.maximo_por_coluna


def test_semente_repete_o_resultado(base):
    assert gerar(Config(jogos_de_7=5, semente=77), base) == gerar(Config(jogos_de_7=5, semente=77), base)


def test_filtro_impossivel_aponta_o_culpado(base):
    with pytest.raises(ErroGerador, match="soma"):
        gerar(Config(soma_maxima=120), base)


def test_popularidade(base):
    p = popularidade(base)
    # valores conferidos com a versão em PHP
    assert np.argsort(p[1:])[:3].tolist() == [39, 49, 40]
    assert set(np.argsort(p)[-2:].tolist()) == {5, 13}


def test_quantidade_de_progressoes():
    assert len(PROGRESSOES) == 331


def test_mascaras():
    m = mascaras(np.array([[1, 2, 3, 4, 5, 60], [1, 2, 3, 40, 50, 60]]))
    assert iguais(m[:1], m[1:]).item() == 4


def test_base_incompleta_e_recusada():
    linhas = ler_csv(CSV)
    with pytest.raises(ErroGerador, match="concurso 10"):
        validar(linhas[:9] + linhas[10:])
