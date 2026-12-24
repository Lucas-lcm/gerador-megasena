"""Leitura dos sorteios: CSV do projeto e planilha oficial da Caixa."""

import csv
import io
from dataclasses import dataclass
from pathlib import Path

import numpy as np
from openpyxl import load_workbook

from . import ErroGerador

COLUNAS = ["concurso", "data", "b1", "b2", "b3", "b4", "b5", "b6", "ganhadores4", "rateio4", "ganhadores5", "rateio5", "arrecadacao"]
_PLANILHA = ["Concurso", "Data do Sorteio", *[f"Bola{i}" for i in range(1, 7)],
             "Ganhadores 4 acertos", "Rateio 4 acertos", "Ganhadores 5 acertos", "Rateio 5 acertos"]


def mascaras(dezenas: np.ndarray) -> np.ndarray:
    """Cada jogo vira um inteiro de 64 bits: comparar jogos passa a ser um E binário."""
    return np.bitwise_or.reduce(np.uint64(1) << dezenas.astype(np.uint64), axis=1)


@dataclass(frozen=True)
class Base:
    dezenas: np.ndarray
    mascaras: np.ndarray
    ganhadores4: np.ndarray
    rateio4: np.ndarray
    rateio5: np.ndarray
    arrecadacao: np.ndarray
    virada: np.ndarray  # True nos concursos da Mega da Virada
    ultimo_concurso: int
    ultima_data: str

    def __len__(self) -> int:
        return len(self.dezenas)

    def ate(self, n: int) -> "Base":
        """Só os n primeiros concursos (usado no teste, para não ver o futuro)."""
        return Base(self.dezenas[:n], self.mascaras[:n], self.ganhadores4[:n], self.rateio4[:n], self.rateio5[:n], self.arrecadacao[:n], self.virada[:n], n, "")


def montar_base(linhas: list[dict]) -> Base:
    dezenas = np.array([[x[f"b{i}"] for i in range(1, 7)] for x in linhas], dtype=np.int64)
    coluna = lambda nome: np.array([x[nome] for x in linhas], dtype=float)
    return Base(dezenas, mascaras(dezenas), coluna("ganhadores4"), coluna("rateio4"), coluna("rateio5"), coluna("arrecadacao"),
                np.array([x["data"][:5] in ("31/12", "01/01") and x["concurso"] > 1000 for x in linhas]), linhas[-1]["concurso"], linhas[-1]["data"])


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
    return {k: str(v) if k == "data" else float(v) if k.startswith(("rateio", "arrec")) else int(float(v)) for k, v in x.items()}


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
    for nome in _PLANILHA:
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
            linhas.append(_linha([_numero(r[indices[0]]), data, *[_numero(r[i]) for i in indices[2:]], _numero(r[arrecadacao])]))
    except (ValueError, IndexError) as e:
        raise ErroGerador("A planilha tem valores que não consegui ler.") from e
    return validar(linhas)
