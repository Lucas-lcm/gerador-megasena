"""Cores e peças visuais. O azul, o laranja e o verde lembram as loterias; não usamos marca nem logotipo da Caixa."""

import streamlit as st

AVISO = "Projeto pessoal de Lucas Cardoso e Antonio Gustavo, sem vínculo com a Caixa. As apostas são feitas nos canais oficiais."

CSS = """
<style>
[data-testid="stHeader"] { background: #0056A4; border-bottom: 4px solid #F7A600; height: 3.75rem; }
[data-testid="stHeader"] * { color: #fff; }
[data-testid="stHeader"]::before { content: "Gerador Mega-Sena"; position: absolute; left: 4rem; top: 50%; transform: translateY(-50%); color: #fff; font-weight: 700; font-size: 1.15rem; white-space: nowrap; }
[data-testid="stSidebar"][aria-expanded="true"] ~ * [data-testid="stHeader"]::before { left: 1.5rem; }
[data-testid="stMainBlockContainer"] { padding-top: 5.5rem; }
[data-testid="stHeading"] h1 { color: #0056A4 !important; }
[data-testid="stToolbarActionButtonIcon"] { filter: brightness(0) invert(1); }
/* na nuvem, o Streamlit põe Share, estrela, lápis e outros à direita: o menu fica antes deles */
.st-key-menu_usuario { position: fixed; top: .65rem; right: 13rem; width: auto !important; z-index: 1000000; }
.st-key-menu_usuario button { background: rgba(255,255,255,.14); border-color: rgba(255,255,255,.55); color: #fff; min-height: 2.3rem; padding: 0 .8rem; }
.st-key-menu_usuario button:hover, .st-key-menu_usuario button:focus { background: rgba(255,255,255,.28); color: #fff; border-color: #fff; }
.st-key-menu_usuario button p { max-width: 9rem; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.dz { display: inline-flex; align-items: center; justify-content: center; width: 2em; height: 2em; margin: .12em; border-radius: 50%; background: #209869; color: #fff; font-weight: 700; font-size: .84rem; }
.dz.fora { background: #E4EBF2; color: #4A5A6B; }
.dz.grande { font-size: 1.15rem; }
.lista { max-height: 30rem; overflow-y: auto; border: 1px solid #D3DEE9; border-radius: .6rem; }
.lista table { width: 100%; border-collapse: collapse; margin: 0; }
.lista th { position: sticky; top: 0; background: #EEF4FA; text-align: left; font-size: .85rem; padding: .5rem .75rem; z-index: 1; }
.lista td { padding: .3rem .75rem; border: 0; border-top: 1px solid #E7EEF5; white-space: nowrap; font-size: .92rem; }
.lista td.bolas { white-space: normal; }
@media (max-width: 640px) { [data-testid="stHeader"]::before { font-size: .95rem; left: 3.3rem; } .st-key-menu_usuario button p { max-width: 4rem; } .stApp:has(.st-key-menu_usuario) [data-testid="stHeader"]::before { content: none; } }
</style>
"""


def aplicar() -> None:
    st.html(CSS)


def bolas(dezenas: list[int], acertadas: set[int] | None = None, grande: bool = False) -> str:
    """Dezenas em bolinhas. Com acertadas, só elas ficam verdes."""
    classe = lambda d: "dz" + (" grande" if grande else "") + (" fora" if acertadas is not None and d not in acertadas else "")
    return "".join(f'<span class="{classe(d)}">{d:02d}</span>' for d in dezenas)


def lista(titulos: list[str], linhas: list[list[str]], coluna_das_bolas: int) -> None:
    """Tabela com bolinhas. Só recebe números e textos do próprio app."""
    cabecalho = "".join(f"<th>{t}</th>" for t in titulos)
    corpo = "".join("<tr>" + "".join(f'<td class="bolas">{c}</td>' if i == coluna_das_bolas else f"<td>{c}</td>" for i, c in enumerate(x)) + "</tr>" for x in linhas)
    st.html(f'<div class="lista"><table><thead><tr>{cabecalho}</tr></thead><tbody>{corpo}</tbody></table></div>')
