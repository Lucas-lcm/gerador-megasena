"""Leitura dos sorteios: CSV do projeto e planilha oficial da Caixa."""

import csv
import io
from dataclasses import dataclass, fields, replace
from datetime import date
from pathlib import Path

import numpy as np
from openpyxl import load_workbook

from . import ErroGerador

COLUNAS = ["concurso", "data", "b1", "b2", "b3", "b4", "b5", "b6", "ganhadores4", "rateio4", "ganhadores5", "rateio5", "arrecadacao",
           "ganhadores6", "rateio6", "acumulado6", "estimativa"]
ESPECIAIS = {3010}  # Mega 30 Anos: concurso especial fora da Virada
CORTES = ((3098, 41.68 / 43.79),)  # (primeiro concurso, fator): a MP 1.407/2026 baixou de 43,79% para 41,68% a parte da arrecadação que vira prêmio
_PLANILHA = ["Concurso", "Data do Sorteio", *[f"Bola{i}" for i in range(1, 7)],
             "Ganhadores 4 acertos", "Rateio 4 acertos", "Ganhadores 5 acertos", "Rateio 5 acertos"]
_DEPOIS = ["Ganhadores 6 acertos", "Rateio 6 acertos", "Acumulado 6 acertos", "Estimativa prêmio"]


def mascaras(dezenas: np.ndarray) -> np.ndarray:
    """Cada jogo vira um inteiro de 64 bits: comparar jogos passa a ser um E binário."""
    return np.bitwise_or.reduce(np.uint64(1) << dezenas.astype(np.uint64), axis=1)


@dataclass(frozen=True)
class Base:
    dezenas: np.ndarray
    mascaras: np.ndarray
    ganhadores4: np.ndarray
    rateio4: np.ndarray
    ganhadores5: np.ndarray
    rateio5: np.ndarray
    arrecadacao: np.ndarray
    virada: np.ndarray  # True nos concursos da Mega da Virada
    ganhadores6: np.ndarray
    rateio6: np.ndarray
    acumulado6: np.ndarray  # valor que ficou para o concurso seguinte
    estimativa: np.ndarray  # prêmio estimado pela Caixa para o concurso seguinte
    datas: np.ndarray  # dias corridos (date.toordinal)
    ultimo_concurso: int
    ultima_data: str

    def __len__(self) -> int:
        return len(self.dezenas)

    @property
    def especial(self) -> np.ndarray:
        return self.virada | np.isin(np.arange(1, len(self) + 1), list(ESPECIAIS))

    def ate(self, n: int) -> "Base":
        """Só os n primeiros concursos (usado no teste, para não ver o futuro)."""
        cortes = {f.name: getattr(self, f.name)[:n] for f in fields(self) if f.type is np.ndarray}
        return replace(self, **cortes, ultimo_concurso=n, ultima_data="")


def correcao_da_virada(base: Base) -> float:
    """Quanto a regra atual paga em relação à da última Virada da base (1 = igual)."""
    ultima = int(np.flatnonzero(base.virada)[-1]) + 1
    fator = 1.0
    for concurso, corte in CORTES:
        if ultima < concurso <= base.ultimo_concurso + 1:
            fator *= corte
    return fator


def montar_base(linhas: list[dict]) -> Base:
    dezenas = np.array([[x[f"b{i}"] for i in range(1, 7)] for x in linhas], dtype=np.int64)
    coluna = lambda nome: np.array([x[nome] for x in linhas], dtype=float)
    return Base(
        dezenas=dezenas, mascaras=mascaras(dezenas), **{c: coluna(c) for c in COLUNAS if c.startswith(("ganhadores", "rateio"))},
        arrecadacao=coluna("arrecadacao"), acumulado6=coluna("acumulado6"), estimativa=coluna("estimativa"),
        virada=np.array([x["data"][:5] in ("31/12", "01/01") and x["concurso"] > 1100 for x in linhas]),
        datas=np.array([date(*map(int, reversed(x["data"].split("/")))).toordinal() for x in linhas]),
        ultimo_concurso=linhas[-1]["concurso"], ultima_data=linhas[-1]["data"],
    )


def validar(linhas: list[dict]) -> list[dict]:
    if len(linhas) < 500:
        raise ErroGerador("A base tem poucos concursos. Baixe a planilha completa da Caixa.")
    linhas = sorted(linhas, key=lambda x: x["concurso"])
    for i, x in enumerate(linhas, 1):
        if x["concurso"] != i:
            raise ErroGerador(f"Falta o concurso {i} (ou há um repetido) na base.")
        d = {x[f"b{j}"] for j in range(1, 7)}
        if len(d) != 6 or min(d) < 1 or max(d) > 60:
            raise ErroGerador(f"Dezenas inválidas no concurso {i}.")
    return linhas


def _linha(valores: list) -> dict:
    x = dict(zip(COLUNAS, valores))
    return {k: str(v) if k == "data" else float(v) if k.startswith(("rateio", "arrec", "acumulado", "estimativa")) else int(float(v)) for k, v in x.items()}


def ler_csv(caminho: Path) -> list[dict]:
    with open(caminho, newline="", encoding="utf-8") as f:
        return validar([_linha([r[c] for c in COLUNAS]) for r in csv.DictReader(f, delimiter=";")])


def _numero(v) -> float:
    if v is None or v == "":
        return 0.0
    if isinstance(v, (int, float)):
        return float(v)
    t = str(v).replace("R$", "").strip()
    return float(t.replace(".", "").replace(",", ".")) if "," in t else float(t)


def ler_planilha(conteudo: bytes) -> list[dict]:
    try:
        livro = load_workbook(io.BytesIO(conteudo), data_only=True)
        tabela = [list(r) for r in livro.worksheets[0].iter_rows(values_only=True)]
    except Exception as e:
        raise ErroGerador("Não consegui abrir a planilha. Baixe de novo o arquivo .xlsx da Caixa.") from e
    cabecalho = [str(c or "").strip() for c in (tabela[0] if tabela else [])]
    indices = []
    for nome in _PLANILHA + _DEPOIS:
        if nome not in cabecalho:
            raise ErroGerador(f'Não achei a coluna "{nome}". Use a planilha de resultados da Mega-Sena, sem alterações.')
        indices.append(cabecalho.index(nome))
    arrecadacao = next((i for i, c in enumerate(cabecalho) if c.startswith("Arrecada")), None)
    if arrecadacao is None:
        raise ErroGerador("Não achei a coluna de arrecadação na planilha.")
    linhas = []
    try:
        for r in tabela[1:]:
            if r[indices[0]] in (None, ""):
                continue
            data = r[indices[1]]
            data = data.strftime("%d/%m/%Y") if hasattr(data, "strftime") else str(data)
            linhas.append(_linha([_numero(r[indices[0]]), data, *[_numero(r[i]) for i in indices[2:len(_PLANILHA)]], _numero(r[arrecadacao]), *[_numero(r[i]) for i in indices[len(_PLANILHA):]]]))
    except (ValueError, IndexError) as e:
        raise ErroGerador("A planilha tem valores que não consegui ler.") from e
    return validar(linhas)
