"""Login único: a senha fica só como hash (scrypt) e a API aceita um token JWT."""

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

from .ajustes import ajuste

HORAS_DE_SESSAO = 8
TENTATIVAS, BLOQUEIO_SEGUNDOS = 5, 60

esquema = OAuth2PasswordBearer(tokenUrl="auth/token")
_falhas: list[float] = []
_trava = threading.Lock()


def _scrypt(senha: str, sal: bytes) -> bytes:
    return hashlib.scrypt(senha.encode(), salt=sal, n=2**15, r=8, p=1, maxmem=64 * 1024 * 1024)


def criar_hash(senha: str) -> str:
    sal = secrets.token_bytes(16)
    return "scrypt:" + base64.urlsafe_b64encode(sal).decode() + ":" + base64.urlsafe_b64encode(_scrypt(senha, sal)).decode()


def _senha_confere(senha: str, guardado: str) -> bool:
    _, sal, esperado = guardado.split(":")
    return hmac.compare_digest(_scrypt(senha, base64.urlsafe_b64decode(sal)), base64.urlsafe_b64decode(esperado))


def _chave() -> bytes:
    # a chave depende também da senha: trocar a senha derruba as sessões abertas
    return hmac.new(ajuste("CHAVE_TOKEN").encode(), ajuste("SENHA_HASH").encode(), hashlib.sha256).digest()


def entrar(usuario: str, senha: str) -> dict:
    with _trava:  # uma verificação por vez: segura tentativa em massa e poupa memória
        agora = time.monotonic()
        _falhas[:] = [t for t in _falhas if agora - t < BLOQUEIO_SEGUNDOS]
        if len(_falhas) >= TENTATIVAS:
            raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, "Muitas tentativas. Espere um minuto e tente de novo.")
        senha_ok = _senha_confere(senha, ajuste("SENHA_HASH"))
        usuario_ok = hmac.compare_digest(usuario.strip().lower().encode(), ajuste("USUARIO").strip().lower().encode())
        if not (senha_ok and usuario_ok):
            _falhas.append(agora)
            raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Usuário ou senha incorretos.", headers={"WWW-Authenticate": "Bearer"})
        _falhas.clear()
    expira = datetime.now(timezone.utc) + timedelta(hours=HORAS_DE_SESSAO)
    token = jwt.encode({"sub": ajuste("USUARIO"), "exp": expira}, _chave(), algorithm="HS256")
    return {"access_token": token, "token_type": "bearer", "expires_in": HORAS_DE_SESSAO * 3600}


def usuario_atual(token: Annotated[str, Depends(esquema)]) -> str:
    try:
        return jwt.decode(token, _chave(), algorithms=["HS256"], options={"require": ["exp", "sub"]})["sub"]
    except jwt.PyJWTError:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Sessão expirada. Entre de novo.", headers={"WWW-Authenticate": "Bearer"})
