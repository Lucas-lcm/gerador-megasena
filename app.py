"""Entrada principal: Streamlit em / e FastAPI em /api, no mesmo servidor.

    streamlit run app.py
"""

import os
from pathlib import Path

import streamlit as st
from starlette.routing import Mount

from api.main import api
from front.cliente import carregar_segredos

carregar_segredos()
os.environ["API_MONTADA"] = "1"

app = st.App(Path(__file__).with_name("streamlit_app.py"), routes=[Mount("/api", app=api)])
