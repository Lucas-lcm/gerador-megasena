"""As 112 colunas do modelo: estatísticas de um jogo de 6 dezenas mais o contexto do concurso.

Tudo sai dos sorteios da Caixa e usa só o que se sabia antes do concurso. Quando a base é atualizada,
as colunas se atualizam sozinhas. O treino e a opinião no app passam por esta mesma função.
"""

from datetime import date, timedelta

import numpy as np

from .sorteios import Base

INICIO = 100  # concursos usados só para formar o histórico inicial
RECENTES = 30  # concursos que definem o "normal da época"

N = np.arange(1, 61)
PAR, MULT3 = N % 2 == 0, N % 3 == 0
PRIMO = np.isin(N, [2, 3, 5, 7, 11, 13, 17, 19, 23, 29, 31, 37, 41, 43, 47, 53, 59])
FIBO = np.isin(N, [1, 2, 3, 5, 8, 13, 21, 34, 55])
LINHA, COLUNA = (N - 1) // 10, (N - 1) % 10
MOLDURA = np.isin(LINHA, [0, 5]) | np.isin(COLUNA, [0, 9])
QUADRANTE = np.where(N <= 30, 0, 2) + (COLUNA >= 5)
MINI = (LINHA // 2) * 5 + COLUNA // 2
# agrupamentos do gerador original em PHP: 30 pares "linhas" (01-03, 02-04, 05-07...) e 30 pares "colunas" (01-60, 02-59...)
PAR_LINHA, PAR_COLUNA = (N - 1) // 4 * 2 + (N - 1) % 4 % 2, np.minimum(N, 61 - N) - 1

GRUPOS = {
    "As 60 dezenas": [f"d{i:02d}" for i in N],
    "Desenho do jogo": ["pares", "soma", "primos", "fibonacci", "multiplos_3", "moldura", "maior_sequencia", "maior_salto", "max_na_linha", "linhas_ocupadas", "max_na_coluna", "colunas_ocupadas",
                        "quadrante_1", "quadrante_2", "quadrante_3", "quadrante_4", "mini_quadrantes", "ate_12", "ate_31", "pares_linhas_php", "pares_colunas_php"],
    "Histórico dos sorteios": ["repetidas", "filtros_aprovados", "freq_total", "freq_100", "quentes", "frias", "prob", "atraso_medio", "atraso_maximo", "atrasadas_20", "faltam_no_ciclo", "duplas_media", "duplas_max",
                               "posicao_media", "posicao_min", "freq_virada", "quadras_passadas", "quinas_passadas", "ternos_passados"],
    "Dados do concurso": ["log_acumulado", "log_estimativa", "vem_acumulado", "log_arrec_anterior", "log_arrec_mediana_30", "estimativa_relativa", "dia_da_semana", "dias_desde_o_anterior", "final_0_ou_5", "especial",
                          "mes", "dia_do_mes"],
}
DO_JOGO = [c for g in list(GRUPOS)[:3] for c in GRUPOS[g]]  # 100 colunas
DO_CONCURSO = GRUPOS["Dados do concurso"]  # 12 colunas
TODAS = DO_JOGO + DO_CONCURSO


def pares_completos(jogos: np.ndarray, grupo: np.ndarray) -> np.ndarray:
    """Quantos pares do agrupamento do PHP o jogo tem por inteiro."""
    return (np.diff(np.sort(grupo[jogos - 1], axis=1), axis=1) == 0).sum(axis=1)


class Historico:
    """O que se sabia sobre as dezenas antes de um concurso."""

    def __init__(self):
        self.i = 0
        self.saiu = np.zeros((0, 60), dtype=np.float32)
        self.total, self.virada = np.zeros(60), np.zeros(60)
        self.atraso, self.sequencia = np.zeros(60, int), np.zeros(60, int)
        self.falta = np.ones(60, bool)
        self.duplas, self.posicao = np.zeros((60, 60)), np.zeros((60, 6))
        self.anterior = np.zeros(60, bool)
        self._linhas: list[np.ndarray] = []

    @classmethod
    def ate(cls, base: Base, n: int) -> "Historico":
        h = cls()
        for i in range(n):
            h.registrar(base.dezenas[i], base.virada[i])
        return h

    def registrar(self, dezenas: np.ndarray, virada: bool) -> None:
        x = np.sort(dezenas) - 1
        m = np.zeros(60, bool)
        m[x] = True
        self.atraso, self.sequencia = np.where(m, 0, self.atraso + 1), np.where(m, self.sequencia + 1, 0)
        self.total += m
        self.virada += m * bool(virada)
        self.falta &= ~m
        if not self.falta.any():
            self.falta = np.ones(60, bool)
        self.duplas[np.ix_(x, x)] += 1 - np.eye(6)
        self.posicao[x, np.arange(6)] += 1
        self.anterior = m
        self._linhas.append(m)
        self.i += 1

    def colunas(self, jogos: np.ndarray) -> np.ndarray:
        """Uma linha por jogo de 6 dezenas, na ordem de DO_JOGO."""
        d = np.sort(np.asarray(jogos), axis=1)
        x, n, i = d - 1, len(d), self.i
        soma = lambda v: v[x].sum(axis=1)
        media = lambda v: v[x].mean(axis=1)
        conta = lambda grupo, k: np.stack([(grupo[x] == g).sum(axis=1) for g in range(k)], axis=1)
        dif = np.diff(d, axis=1)
        seguida = maior = np.ones(n, int)
        for c in dif.T:
            seguida = np.where(c == 1, seguida + 1, 1)
            maior = np.maximum(maior, seguida)
        salto = np.maximum(np.maximum(d[:, 0] - 1, dif.max(axis=1) - 1), 60 - d[:, -1])
        linhas, colunas, quadrantes, minis = conta(LINHA, 6), conta(COLUNA, 10), conta(QUADRANTE, 4), conta(MINI, 15)
        pares, total, primos, fibo, repetidas = soma(PAR), d.sum(axis=1), soma(PRIMO), soma(FIBO), soma(self.anterior)
        filtros = sum(f.astype(int) for f in ((pares >= 1) & (pares <= 5), (total >= 100) & (total <= 265), linhas.max(1) <= 3, colunas.max(1) <= 3, repetidas <= 2, maior <= 3, salto <= 31, fibo <= 4, primos <= 4))
        freq100 = np.array(self._linhas[-100:]).sum(axis=0) / (min(100, i) / 10)
        ordem = np.argsort(np.argsort(-freq100, kind="stable"), kind="stable")
        prob = np.where(self.sequencia > 0, 50 - self.sequencia, 49 + np.minimum(self.atraso, 16))
        a, b = np.triu_indices(6, 1)
        duplas = self.duplas[x[:, a], x[:, b]] / (i * 15 / 1770)
        posicao = self.posicao[x, np.arange(6)] / (i / 60)
        marca = np.zeros((n, 60), dtype=np.float32)
        np.put_along_axis(marca, x, 1, axis=1)
        if len(self.saiu) != i:
            self.saiu = np.array(self._linhas, dtype=np.float32)
        iguais = np.rint(marca @ self.saiu.T).astype(np.int8)
        return np.column_stack([
            marca, pares, total, primos, fibo, soma(MULT3), soma(MOLDURA), maior, salto, linhas.max(1), (linhas > 0).sum(1), colunas.max(1), (colunas > 0).sum(1), quadrantes, (minis > 0).sum(1),
            (d <= 12).sum(1), (d <= 31).sum(1), pares_completos(d, PAR_LINHA), pares_completos(d, PAR_COLUNA),
            repetidas, filtros, media(self.total / (i / 10)), media(freq100), soma(ordem < 20), soma(ordem >= 40), media(prob), media(self.atraso), self.atraso[x].max(1), (self.atraso[x] >= 20).sum(1), soma(self.falta),
            duplas.mean(1), duplas.max(1), posicao.mean(1), posicao.min(1), soma(self.virada), (iguais == 4).sum(1) / i * 1000, (iguais >= 5).sum(1), (iguais == 3).sum(1) / i * 1000,
        ]).astype(float)


def com_arrecadacao(base: Base) -> np.ndarray:
    return (base.arrecadacao > 1e6) & (base.ganhadores4 > 0)


def recentes(base: Base, i: int) -> np.ndarray:
    """Os 30 concursos com arrecadação informada antes do concurso de índice i."""
    antes = np.arange(max(0, i - 60), i)
    return antes[com_arrecadacao(base)[antes]][-RECENTES:]


def contexto(base: Base, i: int, quando: date | None = None, especial: bool | None = None) -> np.ndarray:
    """As 12 colunas do concurso de índice i (0 = primeiro). Para um concurso que ainda não saiu, informe a data."""
    a = i - 1
    dia = quando or date.fromordinal(int(base.datas[i]))
    mediana = np.median(base.arrecadacao[recentes(base, i)])
    return np.array([
        np.log1p(base.acumulado6[a]), np.log1p(base.estimativa[a]), base.ganhadores6[a] == 0, np.log1p(base.arrecadacao[a]), np.log(mediana), np.log1p(base.estimativa[a]) - np.log(mediana),
        dia.weekday(), dia.toordinal() - base.datas[a], (i + 1) % 5 == 0, base.especial[i] if especial is None else especial, dia.month, dia.day], dtype=float)


def proximo(base: Base, concurso: str) -> np.ndarray:
    """Contexto do próximo concurso, se for do tipo pedido; senão, o do último concurso daquele tipo."""
    n = len(base)
    ultimo = date.fromordinal(int(base.datas[-1]))
    viradas = np.flatnonzero(base.virada)
    vem_virada = ultimo.month == 12 and ultimo.day >= 10 and base.estimativa[-1] >= 0.2 * base.arrecadacao[viradas[-1]]
    if concurso == "virada":
        return contexto(base, n, date(ultimo.year, 12, 31), True) if vem_virada else contexto(base, int(viradas[-1]))
    if vem_virada:
        return contexto(base, int(np.flatnonzero(~base.especial)[-1]))
    dias = {date.fromordinal(int(d)).weekday() for d in base.datas[~base.especial][-6:]}
    dia = next(ultimo + timedelta(days=k) for k in range(1, 8) if (ultimo + timedelta(days=k)).weekday() in dias)
    return contexto(base, n, dia, False)
