from itertools import combinations

import numpy as np
import pytest

from api.banco import CSV
from nucleo import ErroGerador, modelo
from nucleo.config import Config
from nucleo.gerador import PROGRESSOES, Regras, gerar, iguais
from nucleo.popularidade import popularidade
from nucleo.recomendacao import premios_estimados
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
        linhas = [{a, a + 2} for b in range(1, 61, 4) for a in (b, b + 1)]  # 01-03, 02-04, 05-07, 06-08...
        assert len(linhas) == 30 and not any(p <= d for p in [*linhas, *({x, 61 - x} for x in range(1, 31))])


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


def test_premio_estimado_segue_a_regra_atual(base):
    comum = premios_estimados(base, "comum")
    assert 600 < comum.quadra < 660  # a mediana dos últimos 100, usada antes, dava R$ 832
    antes, depois = premios_estimados(base.ate(3072), "comum").quadra, premios_estimados(base.ate(3073), "comum").quadra
    assert abs(depois / antes - 4.379 / 6.568) < 0.03  # percebe a mudança de regra já no primeiro concurso
    assert premios_estimados(base, "virada").quadra == pytest.approx(216.76 * 41.68 / 43.79)


def test_modelo_original_e_o_que_o_codigo_treina(base):
    novo, guardado = modelo.treinar(base), modelo.original()
    for parte in ("no_treino", "no_teste"):
        for faixa in modelo.FAIXAS:
            assert novo["avaliacao"][parte][faixa]["auc"] == pytest.approx(guardado["avaliacao"][parte][faixa]["auc"], abs=1e-4)
    assert novo["pesos"]["quadra"]["pesos"] == pytest.approx(guardado["pesos"]["quadra"]["pesos"], abs=1e-3)
    assert guardado["avaliacao"]["no_teste"]["quadra"]["auc"] == pytest.approx(0.9122, abs=1e-4)  # o mesmo número do estudo


def test_opiniao_separa_jogo_popular_de_impopular(base):
    datas, altas = [5, 7, 10, 12, 13, 17], [30, 40, 41, 50, 52, 59]
    for concurso in ("comum", "virada"):
        r = modelo.opinar(modelo.original(), base, [datas, altas, [5, 7, 10, 12, 13, 17, 25, 28]], concurso)
        a, b, c = r["jogos"]
        assert a["menos_gente_quadra"] < 0.1 < 0.9 < b["menos_gente_quadra"] and a["melhor_que"] < 0.05 and b["melhor_que"] > 0.95
        assert a["ganhadores_quadra"] > r["ao_acaso"]["ganhadores_quadra"] > b["ganhadores_quadra"] and a["premio_quina"] < b["premio_quina"]
        assert c["menos_gente_quadra"] < 0.3


def test_quantidade_de_progressoes():
    assert len(PROGRESSOES) == 331


def test_mascaras():
    m = mascaras(np.array([[1, 2, 3, 4, 5, 60], [1, 2, 3, 40, 50, 60]]))
    assert iguais(m[:1], m[1:]).item() == 4


def test_base_incompleta_e_recusada():
    linhas = ler_csv(CSV)
    with pytest.raises(ErroGerador, match="concurso 10"):
        validar(linhas[:9] + linhas[10:])
