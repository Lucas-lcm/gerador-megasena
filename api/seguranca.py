"""Login: as senhas ficam só como hash (scrypt) e a API aceita um token JWT."""

import base64
import hashlib
import hmac
import secrets
import threading
import time
from datetime import datetime, timedelta, timezone
from typing import Annotated

import jwt
from fastapi import Depends, HTTPException, status
from fastapi.security import OAuth2PasswordBearer
from sqlalchemy import select
from sqlalchemy.orm import Session

from .ajustes import ajuste
from .banco import Usuario, sessao

HORAS_DE_SESSAO = 8
TENTATIVAS, BLOQUEIO_SEGUNDOS = 5, 60

esquema = OAuth2PasswordBearer(tokenUrl="auth/token")
_falhas: dict[str, list[float]] = {}
_trava = threading.Lock()


def _scrypt(senha: str, sal: bytes) -> bytes:
    return hashlib.scrypt(senha.encode(), salt=sal, n=2**15, r=8, p=1, maxmem=64 * 1024 * 1024)


def criar_hash(senha: str) -> str:
    sal = secrets.token_bytes(16)
    return "scrypt:" + base64.urlsafe_b64encode(sal).decode() + ":" + base64.urlsafe_b64encode(_scrypt(senha, sal)).decode()


def _senha_confere(senha: str, guardado: str) -> bool:
    _, sal, esperado = guardado.split(":")
    return hmac.compare_digest(_scrypt(senha, base64.urlsafe_b64decode(sal)), base64.urlsafe_b64decode(esperado))


_HASH_FALSO = criar_hash(secrets.token_urlsafe(16))


def _chave() -> bytes:
    return ajuste("CHAVE_TOKEN").encode()


def _hash_de(u: Usuario) -> str:
    return ajuste("SENHA_HASH") if u.principal else (u.senha_hash or "")


def _marca(u: Usuario) -> str:
    """Resumo da senha atual, gravado no token: trocar a senha derruba as sessões abertas."""
    return hmac.new(_chave(), _hash_de(u).encode(), hashlib.sha256).hexdigest()[:32]


def criar_token(u: Usuario) -> dict:
    expira = datetime.now(timezone.utc) + timedelta(hours=HORAS_DE_SESSAO)
    token = jwt.encode({"sub": str(u.id), "marca": _marca(u), "exp": expira}, _chave(), algorithm="HS256")
    return {"access_token": token, "token_type": "bearer", "expires_in": HORAS_DE_SESSAO * 3600}


def senha_temporaria() -> str:
    letras = "abcdefghjkmnpqrstuvwxyz23456789"  # sem caracteres que se confundem
    return "-".join("".join(secrets.choice(letras) for _ in range(4)) for _ in range(4))


def senha_confere(u: Usuario, senha: str) -> bool:
    """Confere a senha e conta os erros de cada usuário."""
    return _verificar(u.usuario, u, senha)


def _verificar(nome: str, u: Usuario | None, senha: str) -> bool:
    with _trava:  # uma verificação por vez: segura tentativa em massa e poupa memória
        agora = time.monotonic()
        for n in [n for n, t in _falhas.items() if agora - t[-1] >= BLOQUEIO_SEGUNDOS]:
            del _falhas[n]
        recentes = [t for t in _falhas.get(nome, []) if agora - t < BLOQUEIO_SEGUNDOS]
        if len(recentes) >= TENTATIVAS:
            raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, "Muitas tentativas. Espere um minuto e tente de novo.")
        # usuário inexistente gasta o mesmo tempo, para não revelar quais nomes existem
        certa = _senha_confere(senha, _hash_de(u) if u else _HASH_FALSO)
        if u is None or not certa:
            _falhas[nome] = recentes + [agora]
            return False
        _falhas.pop(nome, None)
        return True


def entrar(s: Session, usuario: str, senha: str) -> dict:
    nome = usuario.strip().lower()[:60]
    u = s.scalar(select(Usuario).where(Usuario.usuario == nome))
    if not _verificar(nome, u, senha) or not u.ativo:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Usuário ou senha incorretos.", headers={"WWW-Authenticate": "Bearer"})
    return criar_token(u)


def conta_atual(token: Annotated[str, Depends(esquema)], s: Annotated[Session, Depends(sessao)]) -> Usuario:
    """Dono do token, mesmo que ainda precise trocar a senha temporária."""
    try:
        dados = jwt.decode(token, _chave(), algorithms=["HS256"], options={"require": ["exp", "sub"]})
        u = s.get(Usuario, int(dados["sub"]))
        valido = u is not None and u.ativo and hmac.compare_digest(str(dados.get("marca", "")), _marca(u))
    except (jwt.PyJWTError, ValueError):
        valido = False
    if not valido:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Sessão encerrada. Entre de novo.", headers={"WWW-Authenticate": "Bearer"})
    return u


def usuario_atual(u: Annotated[Usuario, Depends(conta_atual)]) -> Usuario:
    if u.trocar_senha:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Troque a senha temporária antes de continuar.")
    return u


def administrador(u: Annotated[Usuario, Depends(usuario_atual)]) -> Usuario:
    if not u.admin:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Só administradores podem fazer isso.")
    return u
