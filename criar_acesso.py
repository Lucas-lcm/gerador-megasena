"""Cria ou troca o administrador principal. Uso: python criar_acesso.py

As outras pessoas são criadas dentro do app, na tela Usuários.
"""

import getpass
import re
import secrets
from pathlib import Path

from api.seguranca import criar_hash

ARQUIVO = Path(__file__).with_name(".streamlit") / "secrets.toml"


def gravar(usuario: str, senha: str) -> None:
    novos = {"USUARIO": usuario, "SENHA_HASH": criar_hash(senha), "CHAVE_TOKEN": secrets.token_urlsafe(48)}
    linhas = ARQUIVO.read_text(encoding="utf-8").splitlines() if ARQUIVO.is_file() else []
    linhas = [x for x in linhas if not re.match(r"\s*(USUARIO|SENHA_HASH|CHAVE_TOKEN)\s*=", x)]
    ARQUIVO.parent.mkdir(exist_ok=True)
    ARQUIVO.write_text("\n".join([f'{k} = "{v}"' for k, v in novos.items()] + linhas) + "\n", encoding="utf-8")


if __name__ == "__main__":
    usuario = input("Usuário: ").strip()
    if not re.fullmatch(r"[A-Za-z0-9._@-]{3,60}", usuario):
        raise SystemExit("Use de 3 a 60 letras, números, ponto, hífen, _ ou @.")
    senha = getpass.getpass("Senha (não aparece ao digitar): ")
    if len(senha) < 10:
        raise SystemExit("Use pelo menos 10 caracteres: o endereço do app fica na internet.")
    if senha != getpass.getpass("Repita a senha: "):
        raise SystemExit("As senhas não são iguais.")
    gravar(usuario, senha)
    print("Pronto. Se o app já está na nuvem, copie .streamlit/secrets.toml para os Secrets dele.")
