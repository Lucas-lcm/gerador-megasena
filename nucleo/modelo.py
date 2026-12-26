"""O modelo que dá a opinião sobre os jogos: treino, versões e previsão.

Duas perguntas, dois modelos para cada:
- "Se este jogo for sorteado, divide o prêmio com menos gente que o normal?" (quadra e quina): regressão logística, 112 colunas.
- "Quantos ganhadores por real apostado?": regressão de Poisson, só com as 100 colunas do jogo.

O treino usa o scikit-learn. A previsão usa só os pesos guardados. O modelo não muda a chance de acertar.
"""

import json
from datetime import datetime, timezone
from itertools import combinations
from pathlib import Path

import numpy as np

from . import ErroGerador
from .estatisticas import DO_JOGO, GRUPOS, INICIO, RECENTES, TODAS, Historico, com_arrecadacao, contexto, proximo, recentes
from .sorteios import Base, correcao_da_virada

ARQUIVO = Path(__file__).resolve().parent.parent / "dados" / "modelo.json"
TREINO, SEMENTE = 0.8, 2026
C_LOGISTICA, ALFA_POISSON, ALFA_QUINA = 0.03, 0.3, 0.001  # escolhidos no estudo, só com concursos de treino
FAIXAS = ("quadra", "quina")
GRUPOS_POR_JOGO, SORTEIOS_POR_JOGO, AO_ACASO = 60, 60, 3000


# ------------------------------------------------------------------ dados

def _exigir_base_completa(base: Base) -> None:
    if not base.estimativa[-1] and not base.acumulado6[-1]:
        raise ErroGerador("A base de sorteios está sem os dados que o modelo usa. Um administrador precisa enviar a planilha da Caixa em Sorteios.")


def _taxa(base: Base, faixa: str) -> np.ndarray:
    """Ganhadores por real apostado."""
    g = base.ganhadores4 if faixa == "quadra" else base.ganhadores5
    return np.where(com_arrecadacao(base), g / np.maximum(base.arrecadacao, 1), np.nan)


def _ritmo(base: Base, i: int) -> float:
    """Ganhadores da quadra por real nos 30 concursos anteriores ao de índice i: a combinação média da época."""
    k = recentes(base, i)
    return float(base.ganhadores4[k].sum() / base.arrecadacao[k].sum())


def tabela(base: Base) -> dict:
    """Uma linha por concurso com arrecadação informada: colunas conhecidas antes do sorteio e o que aconteceu."""
    ok, h, linhas = com_arrecadacao(base), Historico(), []
    t4, t5 = _taxa(base, "quadra"), _taxa(base, "quina")
    for i in range(len(base)):
        k = recentes(base, i) if i >= INICIO and ok[i] else []
        if len(k) == RECENTES:
            linhas.append((i, np.concatenate([h.colunas(base.dezenas[i:i + 1])[0], contexto(base, i)]), t4[i] < np.median(t4[k]), t5[i] < np.median(t5[k]), _ritmo(base, i)))
        h.registrar(base.dezenas[i], base.virada[i])
    i, X, y4, y5, ritmo = (np.array(c) for c in zip(*linhas))
    return {"i": i, "X": X, "quadra": y4.astype(int), "quina": y5.astype(int), "ritmo": ritmo}


# ------------------------------------------------------------------ treino

def _ajustar(base: Base, t: dict, linhas: np.ndarray) -> dict:
    from sklearn.linear_model import LogisticRegression, PoissonRegressor
    from sklearn.preprocessing import StandardScaler

    X, i = t["X"][linhas], t["i"][linhas]
    escala = StandardScaler().fit(X)
    Z, m = escala.transform(X), {"media": escala.mean_.tolist(), "desvio": escala.scale_.tolist()}
    for faixa in FAIXAS:
        r = LogisticRegression(alpha=1 / C_LOGISTICA, max_iter=3000).fit(Z, t[faixa][linhas])
        m[faixa] = {"pesos": r.coef_[0].tolist(), "base": float(r.intercept_[0])}
    # contagem: ganhadores observados sobre os esperados para uma combinação média da época
    esperado = t["ritmo"][linhas] * base.arrecadacao[i]
    p = PoissonRegressor(alpha=ALFA_POISSON, max_iter=3000).fit(Z[:, :len(DO_JOGO)], base.ganhadores4[i] / esperado, sample_weight=esperado / esperado.mean())
    m["contagem"] = {"pesos": p.coef_.tolist(), "base": float(p.intercept_)}
    # quina: poucos ganhadores por concurso, então aproveita a nota da quadra
    nota = np.log(p.predict(Z[:, :len(DO_JOGO)]))[:, None]
    fator = base.ganhadores5[i].sum() / esperado.sum()
    esperado5 = esperado * fator
    q = PoissonRegressor(alpha=ALFA_QUINA, max_iter=3000).fit(nota, base.ganhadores5[i] / esperado5, sample_weight=esperado5 / esperado5.mean())
    m["contagem_quina"] = {"expoente": float(q.coef_[0]), "base": float(q.intercept_), "fator": float(fator)}
    return m


def _padronizar(m: dict, X: np.ndarray) -> np.ndarray:
    n = X.shape[1]
    return (X - np.array(m["media"][:n])) / np.array(m["desvio"][:n])


def probabilidade(m: dict, X: np.ndarray, faixa: str) -> np.ndarray:
    return 1 / (1 + np.exp(-(_padronizar(m, X) @ np.array(m[faixa]["pesos"]) + m[faixa]["base"])))


def popularidade_relativa(m: dict, X: np.ndarray, faixa: str) -> np.ndarray:
    """Ganhadores sobre os de uma combinação média da época: 1 = na média, 0,8 = 20% menos gente."""
    nota = _padronizar(m, X[:, :len(DO_JOGO)]) @ np.array(m["contagem"]["pesos"]) + m["contagem"]["base"]
    return np.exp(nota if faixa == "quadra" else m["contagem_quina"]["expoente"] * nota + m["contagem_quina"]["base"])


def _medir(m: dict, t: dict, linhas: np.ndarray, base: Base) -> dict:
    from sklearn.metrics import accuracy_score, confusion_matrix, log_loss, roc_auc_score

    X, i, saida = t["X"][linhas], t["i"][linhas], {}
    for faixa in FAIXAS:
        y, p = t[faixa][linhas], probabilidade(m, X, faixa)
        saida[faixa] = {"auc": float(roc_auc_score(y, p)), "acuracia": float(accuracy_score(y, p >= 0.5)), "log_loss": float(log_loss(y, p, labels=[0, 1])), "matriz": confusion_matrix(y, p >= 0.5, labels=[0, 1]).tolist()}
        g, r = (base.ganhadores4, base.rateio4) if faixa == "quadra" else (base.ganhadores5, base.rateio5)
        ritmo = t["ritmo"][linhas] * (1 if faixa == "quadra" else m["contagem_quina"]["fator"])
        medio = g[i] * r[i] / base.arrecadacao[i] / ritmo  # prêmio se a combinação tivesse popularidade média
        erro = lambda previsto: float(np.median(np.abs(previsto / r[i] - 1)[~base.especial[i] & (g[i] > 0)]))
        with np.errstate(divide="ignore", invalid="ignore"):  # concursos sem ganhador na faixa ficam fora da conta
            saida[faixa] |= {"erro_premio": erro(medio / popularidade_relativa(m, X, faixa)), "erro_premio_sem_modelo": erro(medio)}
    return saida


def _peso_dos_grupos(m: dict, t: dict, linhas: np.ndarray) -> dict:
    """Quanto a AUC da quadra cai no teste quando um grupo de colunas é embaralhado."""
    from sklearn.metrics import roc_auc_score

    rng, X, y = np.random.default_rng(SEMENTE), t["X"][linhas], t["quadra"][linhas]
    cheio, saida = roc_auc_score(y, probabilidade(m, X, "quadra")), {}
    for grupo, nomes in GRUPOS.items():
        k, quedas = [TODAS.index(c) for c in nomes], []
        for _ in range(30):
            E = X.copy()
            E[:, k] = X[rng.permutation(len(X))][:, k]
            quedas.append(cheio - roc_auc_score(y, probabilidade(m, E, "quadra")))
        saida[grupo] = float(np.mean(quedas))
    return saida


def treinar(base: Base) -> dict:
    """Mede com 80% dos concursos no treino e 20% no teste; depois treina de novo com todos, que é o que o app usa."""
    import sklearn

    _exigir_base_completa(base)
    t = tabela(base)
    n, corte = len(t["i"]), int(len(t["i"]) * TREINO)
    antigos, novos = np.arange(corte), np.arange(corte, n)
    teste = _ajustar(base, t, antigos)
    faixa = lambda k: [int(t["i"][k[0]]) + 1, int(t["i"][k[-1]]) + 1]
    return {
        "criado_em": datetime.now(timezone.utc).isoformat(timespec="seconds"), "scikit_learn": sklearn.__version__, "ultimo_concurso": base.ultimo_concurso, "concursos": n,
        "avaliacao": {"treino": faixa(antigos), "teste": faixa(novos), "no_treino": _medir(teste, t, antigos, base), "no_teste": _medir(teste, t, novos, base), "peso_dos_grupos": _peso_dos_grupos(teste, t, novos)},
        "pesos": _ajustar(base, t, np.arange(n)),
    }


def original() -> dict:
    return json.loads(ARQUIVO.read_text(encoding="utf-8"))


def acompanhar(modelo: dict, base: Base) -> dict | None:
    """Como o modelo foi nos concursos que saíram depois do treino. Precisa de pelo menos 30."""
    if base.ultimo_concurso < modelo["ultimo_concurso"] + 30 or not (base.estimativa[-1] or base.acumulado6[-1]):
        return None
    t = tabela(base)
    novos = np.flatnonzero(t["i"] >= modelo["ultimo_concurso"])
    if len(novos) < 30 or any(len(set(t[f][novos])) < 2 for f in FAIXAS):
        return None
    m = _medir(modelo["pesos"], t, novos, base)
    return {"concursos": len(novos), **{f: m[f] for f in FAIXAS}}


# ------------------------------------------------------------------ opinião

_guardado: tuple[tuple, Historico] | None = None


def _historico(base: Base) -> Historico:
    """Histórico até o último concurso; só refaz quando a base muda."""
    global _guardado
    chave, atual = (len(base), int(base.mascaras[-1])), _guardado
    if atual is None or atual[0] != chave:
        atual = _guardado = (chave, Historico.ate(base, len(base)))
    return atual[1]


def _parte_do_premio(base: Base, concurso: str, faixa: str) -> float:
    """Fração da arrecadação que vai para a faixa, pela regra em vigor: sai do último concurso daquele tipo."""
    g, r = (base.ganhadores4, base.rateio4) if faixa == "quadra" else (base.ganhadores5, base.rateio5)
    tipo = base.virada if concurso == "virada" else ~base.especial
    i = int(np.flatnonzero(tipo & (g > 0) & com_arrecadacao(base))[-1])
    return float(g[i] * r[i] / base.arrecadacao[i]) * (correcao_da_virada(base) if concurso == "virada" else 1)


def _completar(jogos: list[list[int]], acertos: int, rng: np.random.Generator) -> np.ndarray:
    """Sorteios ao acaso em que cada jogo faz exatamente esse número de acertos."""
    saida = np.empty((len(jogos), SORTEIOS_POR_JOGO, 6), dtype=np.int64)
    for k, j in enumerate(jogos):
        j = np.array(j)
        fora = np.setdiff1d(np.arange(1, 61), j)
        dentro = np.argsort(rng.random((SORTEIOS_POR_JOGO, len(j))), axis=1)[:, :acertos]
        resto = np.argsort(rng.random((SORTEIOS_POR_JOGO, len(fora))), axis=1)[:, :6 - acertos]
        saida[k] = np.concatenate([j[dentro], fora[resto]], axis=1)
    return saida.reshape(-1, 6)


def _grupos_de_seis(jogo: list[int], rng: np.random.Generator) -> np.ndarray:
    g = np.array(list(combinations(jogo, 6)))
    return g if len(g) <= GRUPOS_POR_JOGO else g[rng.choice(len(g), GRUPOS_POR_JOGO, replace=False)]


def _em_partes(f, x: np.ndarray) -> np.ndarray:
    return np.concatenate([f(x[a:a + 5000]) for a in range(0, len(x), 5000)])


def opinar(modelo: dict, base: Base, jogos: list[list[int]], concurso: str) -> dict:
    """O que o modelo acha de cada jogo. Em jogos de 7 ou mais dezenas, vale a média dos grupos de 6."""
    m, rng = modelo["pesos"], np.random.default_rng(SEMENTE)
    _exigir_base_completa(base)
    h, momento = _historico(base), proximo(base, concurso)
    ritmo = _ritmo(base, len(base))

    def notas(seis: np.ndarray) -> np.ndarray:
        X = h.colunas(seis)
        T = np.column_stack([X, np.tile(momento, (len(X), 1))])
        return np.column_stack([probabilidade(m, T, "quadra"), probabilidade(m, T, "quina"), popularidade_relativa(m, X, "quadra"), popularidade_relativa(m, X, "quina")])

    grupos = [_grupos_de_seis(j, rng) for j in jogos]
    todas = _em_partes(notas, np.concatenate(grupos))
    por_jogo = np.array([p.mean(axis=0) for p in np.split(todas, np.cumsum([len(g) for g in grupos])[:-1])])
    acaso = _em_partes(notas, np.sort(np.argsort(rng.random((AO_ACASO, 60)), axis=1)[:, :6] + 1, axis=1))

    # prêmio de uma faixa: parte da arrecadação reservada a ela ÷ ganhadores por real, na média dos sorteios em que o jogo a acerta
    taxa = {"quadra": ritmo, "quina": ritmo * m["contagem_quina"]["fator"]}
    premio, premio_acaso = {}, {}
    for faixa, acertos, coluna in (("quadra", 4, 2), ("quina", 5, 3)):
        cheio = _parte_do_premio(base, concurso, faixa) / taxa[faixa]
        rel = _em_partes(notas, _completar(jogos, acertos, rng))[:, coluna].reshape(len(jogos), -1)
        premio[faixa], premio_acaso[faixa] = cheio * (1 / rel).mean(axis=1), float(cheio * (1 / acaso[:, coluna]).mean())
    media = lambda p: (p[:, 0] + p[:, 1]) / 2
    posicao = (media(acaso)[None, :] < media(por_jogo)[:, None]).mean(axis=1)
    descrever = lambda p: {"menos_gente_quadra": float(p[0]), "menos_gente_quina": float(p[1]), "ganhadores_quadra": float(p[2] * taxa["quadra"] * 1e6), "ganhadores_quina": float(p[3] * taxa["quina"] * 1e6)}
    return {
        "concurso": concurso, "ultimo_concurso": base.ultimo_concurso,
        "jogos": [{**descrever(p), "melhor_que": float(posicao[k]), "premio_quadra": float(premio["quadra"][k]), "premio_quina": float(premio["quina"][k])} for k, p in enumerate(por_jogo)],
        "ao_acaso": {**descrever(acaso.mean(axis=0)), "premio_quadra": premio_acaso["quadra"], "premio_quina": premio_acaso["quina"]},
    }


if __name__ == "__main__":  # python -m nucleo.modelo: refaz o modelo que vem com o projeto
    from .sorteios import ler_csv, montar_base

    novo = treinar(montar_base(ler_csv(ARQUIVO.with_name("sorteios.csv"))))
    ARQUIVO.write_text(json.dumps(novo, ensure_ascii=False), encoding="utf-8")
    print(json.dumps(novo["avaliacao"], ensure_ascii=False, indent=1))
