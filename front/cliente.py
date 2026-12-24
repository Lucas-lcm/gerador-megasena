"""Conversa do front com a API, sempre por HTTP e com token."""

import os
import socket
import threading
import time

import httpx
import streamlit as st

from api.ajustes import NOMES, ajuste


class ErroApi(Exception):
    pass


class SessaoExpirada(ErroApi):
    pass


def carregar_segredos() -> None:
    """Leva os Secrets do Streamlit para o ambiente, onde a API os lê."""
    try:
        for nome in NOMES:
            if nome in st.secrets:
                os.environ.setdefault(nome, str(st.secrets[nome]))
    except FileNotFoundError:  # sem secrets.toml: a API responde dizendo o que falta
        pass


@st.cache_resource(show_spinner="Iniciando a API...")
def _api_interna() -> str:
    """Plano B: sobe a API em segundo plano quando ela não veio junto (streamlit run streamlit_app.py)."""
    import uvicorn

    from api.main import api

    soquete = socket.socket()
    soquete.bind(("127.0.0.1", 0))
    servidor = uvicorn.Server(uvicorn.Config(api, log_level="warning"))
    threading.Thread(target=servidor.run, kwargs={"sockets": [soquete]}, daemon=True).start()
    for _ in range(100):
        if servidor.started:
            return f"http://127.0.0.1:{soquete.getsockname()[1]}"
        time.sleep(0.1)
    raise RuntimeError("A API não iniciou.")


def endereco() -> str:
    externa = ajuste("API_URL", "")
    if externa:
        return externa.rstrip("/")
    if os.environ.get("API_MONTADA"):  # definido por app.py
        prefixo = (st.get_option("server.baseUrlPath") or "").strip("/")
        return f"http://127.0.0.1:{st.get_option('server.port')}{'/' + prefixo if prefixo else ''}/api"
    return _api_interna()


def _mensagem(r: httpx.Response) -> str:
    try:
        detalhe = r.json()["detail"]
    except Exception:
        return f"A API respondeu com erro {r.status_code}."
    if isinstance(detalhe, list):
        return " ".join(str(d.get("msg", "")).removeprefix("Value error, ") for d in detalhe)
    return str(detalhe)


def chamar(metodo: str, caminho: str, **kw):
    cabecalhos = {"Authorization": f"Bearer {st.session_state['token']}"} if st.session_state.get("token") else {}
    try:
        r = httpx.request(metodo, endereco() + caminho, headers=cabecalhos, timeout=httpx.Timeout(180, connect=15), trust_env=bool(ajuste("API_URL", "")), **kw)
    except httpx.HTTPError as e:
        raise ErroApi("Não consegui falar com a API. Tente de novo em instantes.") from e
    if r.status_code == 401 and cabecalhos:
        raise SessaoExpirada(_mensagem(r))
    if r.is_error:
        raise ErroApi(_mensagem(r))
    return r.json() if r.content else None
