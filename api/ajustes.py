"""Ajustes sensíveis: variáveis de ambiente ou .streamlit/secrets.toml (nunca no código)."""

import os
import tomllib
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
NOMES = ("USUARIO", "SENHA_HASH", "CHAVE_TOKEN", "DATABASE_URL", "API_URL", "DOCUMENTO_MODELO")


class AjusteAusente(RuntimeError):
    pass


def ajuste(nome: str, padrao: str | None = None) -> str:
    valor = os.environ.get(nome)
    if not valor:
        arquivo = RAIZ / ".streamlit" / "secrets.toml"
        if arquivo.is_file():
            valor = tomllib.loads(arquivo.read_text(encoding="utf-8")).get(nome)
    if valor:
        return str(valor)
    if padrao is None:
        raise AjusteAusente(f"Falta configurar {nome}. Rode criar_acesso.py e copie o secrets.toml para os Secrets do app.")
    return padrao
