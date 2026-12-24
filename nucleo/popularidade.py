"""Quais dezenas são mais apostadas, estimado pelos ganhadores da quadra."""

import numpy as np

from .sorteios import Base


def _relativo_a_epoca(v: np.ndarray, janela: int = 50) -> np.ndarray:
    """Divide cada valor pela mediana dos concursos vizinhos (tira o efeito do tempo)."""
    return np.array([v[i] / np.median(v[max(0, i - janela):i + janela + 1]) for i in range(len(v))])


def popularidade(base: Base, regularizacao: float = 5.0) -> np.ndarray:
    """Nota por dezena (índices 1 a 60). Positivo = mais apostada; negativo = menos.

    Regressão com regularização: quanto os ganhadores da quadra, por real arrecadado,
    sobem ou descem quando a dezena é sorteada.
    """
    ok = (base.arrecadacao > 1e6) & (base.ganhadores4 > 0)
    y = np.log(_relativo_a_epoca(base.ganhadores4[ok] / base.arrecadacao[ok]))
    x = np.zeros((ok.sum(), 60))
    np.put_along_axis(x, base.dezenas[ok] - 1, 1.0, axis=1)
    x -= 0.1  # 6 dezenas em 60
    pesos = np.linalg.solve(x.T @ x + regularizacao * np.eye(60), x.T @ (y - y.mean()))
    return np.concatenate([[0.0], pesos])
