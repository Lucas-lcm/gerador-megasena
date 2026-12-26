"""Front do gerador. Não calcula nada: tudo passa pela API."""

import csv
import io
import re
from datetime import datetime
from zoneinfo import ZoneInfo

import pandas as pd
import streamlit as st

from front.cliente import ErroApi, SessaoExpirada, carregar_segredos, chamar
from front.visual import AVISO, aplicar, bolas, lista
from nucleo.config import LIMITES, PRECOS

st.set_page_config(page_title="Gerador Mega-Sena", page_icon=":material/casino:", layout="centered")
aplicar()
carregar_segredos()


def reais(v: float, casas: int = 0) -> str:
    return "R$ " + f"{v:,.{casas}f}".replace(",", "_").replace(".", ",").replace("_", ".")


def milhar(v: float) -> str:
    return f"{v:,.0f}".replace(",", ".")


def percentual(v: float, casas: int = 1, sinal: bool = False) -> str:
    return f"{100 * v:{'+' if sinal else ''}.{casas}f}%".replace(".", ",")


def quando(iso: str) -> str:
    d = datetime.fromisoformat(iso)
    d = d if d.tzinfo else d.replace(tzinfo=ZoneInfo("UTC"))  # o SQLite devolve sem fuso
    return d.astimezone(ZoneInfo("America/Sao_Paulo")).strftime("%d/%m/%Y %H:%M")


def sair(aviso: str = "") -> None:
    st.session_state.clear()
    if aviso:
        st.session_state["aviso"] = aviso
    st.rerun()


def pedir(metodo: str, caminho: str, **kw):
    """Chama a API; mostra o erro na tela e devolve None se algo falhar."""
    try:
        return chamar(metodo, caminho, **kw)
    except SessaoExpirada as e:
        sair(str(e))
    except ErroApi as e:
        st.error(str(e).replace("$", r"\$"))
    return None


# ---------------------------------------------------------------- entrada

def tela_login() -> None:
    st.title("Entrar")
    if aviso := st.session_state.pop("aviso", ""):
        st.warning(aviso)
    with st.form("login"):
        usuario = st.text_input("Usuário", autocomplete="username")
        senha = st.text_input("Senha", type="password", autocomplete="current-password")
        enviou = st.form_submit_button("Entrar", type="primary")
    if enviou and not (usuario and senha):
        st.error("Preencha usuário e senha.")
    elif enviou:
        if r := pedir("POST", "/auth/token", data={"username": usuario, "password": senha}):
            st.session_state["token"] = r["access_token"]
            if conta := pedir("GET", "/conta"):
                st.session_state["conta"] = conta
                st.rerun()
    st.caption(AVISO)


def formulario_de_senha(rotulo_atual: str) -> bool:
    """Troca a própria senha. Devolve True quando deu certo."""
    with st.form("trocar_senha", clear_on_submit=False):
        atual = st.text_input(rotulo_atual, type="password", autocomplete="current-password")
        nova = st.text_input("Nova senha", type="password", autocomplete="new-password", help="Pelo menos 10 caracteres.")
        repete = st.text_input("Repita a nova senha", type="password", autocomplete="new-password")
        enviou = st.form_submit_button("Trocar senha", type="primary")
    if not enviou:
        return False
    if not (atual and nova and repete):
        st.error("Preencha os três campos.")
    elif len(nova) < 10:
        st.error("A nova senha precisa ter pelo menos 10 caracteres.")
    elif nova != repete:
        st.error("As duas senhas novas não são iguais.")
    elif r := pedir("PUT", "/conta/senha", json={"senha_atual": atual, "senha_nova": nova}):
        st.session_state["token"] = r["access_token"]
        st.session_state["conta"]["trocar_senha"] = False
        return True
    return False


def tela_primeiro_acesso() -> None:
    st.title("Escolha sua senha")
    st.write(f"Olá, **{st.session_state['conta']['usuario']}**. Você entrou com uma senha temporária. Troque por uma só sua para continuar.")
    if formulario_de_senha("Senha temporária"):
        st.rerun()
    if st.button("Sair", icon=":material/logout:"):
        sair()


@st.dialog("Trocar senha")
def dialogo_senha() -> None:
    if st.session_state["conta"]["principal"]:
        st.write("A senha do administrador principal fica nos Secrets do app. Para trocar, rode `python criar_acesso.py` e copie o novo `secrets.toml` para o Streamlit.")
    elif formulario_de_senha("Senha atual"):
        st.success("Senha trocada. As outras sessões abertas foram encerradas.")


def menu_do_usuario() -> None:
    """Quem está conectado, no canto superior direito."""
    conta = st.session_state["conta"]
    with st.container(key="menu_usuario"), st.popover(conta["usuario"], icon=":material/account_circle:"):
        st.caption("Administrador" if conta["admin"] else "Usuário")
        if st.button("Trocar senha", icon=":material/key:", type="tertiary"):
            dialogo_senha()
        if st.button("Sair", icon=":material/logout:", type="tertiary"):
            sair()


# ---------------------------------------------------------------- partes comuns

def texto_dos_jogos(a: dict) -> str:
    r = a["resumo"]
    linhas = [a["nome"], "=" * 44]
    linhas += [f"{i:03d} | {len(j)} dezenas | {' '.join(f'{d:02d}' for d in j)}" for i, j in enumerate(a["jogos"], 1)]
    linhas += ["=" * 44, f"Jogos: {r['quantidade']} | Custo: {reais(r['custo'], 2)}",
               f"Base: concursos 1 a {r['ultimo_concurso']} | Semente: {r['semente']}"]
    return "\r\n".join(linhas) + "\r\n"


def csv_dos_jogos(a: dict) -> bytes:
    maior = max(len(j) for j in a["jogos"])
    f = io.StringIO()
    w = csv.writer(f, delimiter=";")
    w.writerow(["jogo", *[f"d{i}" for i in range(1, maior + 1)]])
    w.writerows([i, *[f"{d:02d}" for d in j]] for i, j in enumerate(a["jogos"], 1))
    return f.getvalue().encode("utf-8-sig")


def parecer(o: dict) -> str:
    """Traduz as duas probabilidades do modelo em uma frase."""
    p = (o["menos_gente_quadra"] + o["menos_gente_quina"]) / 2
    return "Divide com menos gente" if p >= .7 else "Tende a menos gente" if p >= .5 else "Tende a mais gente" if p >= .3 else "Divide com mais gente"


PARA_QUE_SERVE = ("Todo jogo com a mesma quantidade de dezenas tem a mesma chance. O que muda é **com quantas pessoas você divide o prêmio**. "
                  "O modelo estima isso: quanto menos disputado o jogo, mais a quadra e a quina tendem a pagar, se você acertar.")


def concurso_da_opiniao(padrao: str, chave: str) -> str:
    return st.segmented_control("Concurso", list(CONCURSOS), format_func=CONCURSOS.get, default=padrao, required=True, key=chave)


def tabela_da_opiniao(a: dict) -> pd.DataFrame | None:
    """Mostra o resumo da opinião e devolve a tabela por jogo."""
    st.markdown(PARA_QUE_SERVE)
    x, y = st.columns([3, 2], vertical_alignment="bottom")
    nome = a["nome"].lower()
    virada = "virada" in nome or ("comum" not in nome and datetime.now(ZoneInfo("America/Sao_Paulo")).month == 12)
    with x:
        concurso = concurso_da_opiniao("virada" if virada else "comum", f"op_concurso{a['id']}")
    y.page_link(PAGINA_MODELO, label="Entenda o modelo", icon=":material/neurology:")
    with st.spinner("Consultando o modelo..."):
        r = pedir("GET", f"/apostas/{a['id']}/opiniao", params={"concurso": concurso})
    if r is None:
        return None
    jogos, acaso = r["jogos"], r["ao_acaso"]
    media = lambda c: sum(o[c] for o in jogos) / len(jogos)
    c1, c2, c3 = st.columns(3)
    c1.metric("Menos disputado que", f"{percentual(media('melhor_que'), 0)} dos jogos", help="Média dos seus jogos, comparados com 3.000 jogos ao acaso.")
    for coluna, faixa in ((c2, "quadra"), (c3, "quina")):
        v, base = media(f"premio_{faixa}"), acaso[f"premio_{faixa}"]
        coluna.metric(f"{faixa.capitalize()}, se acertar", dinheiro(reais(v)), f"{percentual(v / base - 1, 0, True)} ante um jogo ao acaso", help=dinheiro(f"Quanto a {faixa} tende a pagar quando um jogo seu a acerta. Um jogo ao acaso: {reais(base)}."))
    if fracos := sum(o["melhor_que"] < 0.5 for o in jogos):
        st.info(f"{fracos} {'jogo é mais disputado' if fracos == 1 else 'jogos são mais disputados'} que a maioria. Se quiser melhorar a aposta, são os primeiros a trocar.")
    else:
        st.info("Todos os seus jogos são menos disputados que a maioria. Não há jogo que valha trocar por esse motivo.")
    decimal = lambda v, casas: f"{v:.{casas}f}".replace(".", ",")
    return pd.DataFrame({
        "Jogo": [f"{i:03d}" for i in range(1, len(jogos) + 1)], "Dezenas": ["  ".join(f"{d:02d}" for d in j) for j in a["jogos"]], "Opinião": [parecer(o) for o in jogos],
        "Menos disputado que": [percentual(o["melhor_que"], 0) for o in jogos],
        "Menos gente na quadra": [percentual(o["menos_gente_quadra"], 0) for o in jogos], "Menos gente na quina": [percentual(o["menos_gente_quina"], 0) for o in jogos],
        "Ganhadores da quadra": [decimal(o["ganhadores_quadra"], 0) for o in jogos], "Ganhadores da quina": [decimal(o["ganhadores_quina"], 2) for o in jogos],
        "Quadra paga": [reais(o["premio_quadra"]) for o in jogos], "Quina paga": [reais(o["premio_quina"]) for o in jogos]})


EXPLICACAO = {
    "Opinião": "Resumo das chances de menos gente na quadra e na quina.",
    "Menos disputado que": "Parte de 3.000 jogos ao acaso que o modelo acha mais disputados que este.",
    "Menos gente na quadra": "Se estas dezenas forem sorteadas: chance de a quadra ter menos ganhadores que o normal da época.",
    "Menos gente na quina": "O mesmo, para a quina.",
    "Ganhadores da quadra": "Se estas dezenas forem sorteadas: ganhadores para cada milhão de reais apostado no concurso.",
    "Ganhadores da quina": "O mesmo, para a quina.",
    "Quadra paga": "Quanto a quadra tende a pagar quando este jogo faz 4 acertos.",
    "Quina paga": "Quanto a quina tende a pagar quando este jogo faz 5 acertos.",
}


def mostrar_aposta(a: dict) -> None:
    r = a["resumo"]
    c1, c2, c3, c4 = st.columns([2, 3, 3, 5])
    c1.metric("Jogos", r["quantidade"])
    c2.metric("Custo", reais(r["custo"]))
    c3.metric("Algum prêmio", f"1 em {milhar(r['premio_1_em'])}" if r["premio_1_em"] else "–", help="Chance de pelo menos uma quadra, por simulação de 300 mil sorteios.")
    c4.metric("Sena", f"1 em {milhar(r['sena_1_em'])}", help="A chance da sena só depende do valor apostado, não das dezenas escolhidas.")
    opiniao = tabela_da_opiniao(a) if st.toggle("Ver a opinião do modelo", key=f"opiniao{a['id']}", help="Mostra se cada jogo tende a dividir o prêmio com pouca ou muita gente.") else None
    if opiniao is None:
        lista(["Jogo", "Dezenas", "Preço"], [[f"{i:03d}", bolas(j), reais(PRECOS[len(j)])] for i, j in enumerate(a["jogos"], 1)], 1)
    else:
        st.dataframe(opiniao, hide_index=True, width="stretch", height=min(35 * len(opiniao) + 38, 520),
                     column_config={"Jogo": st.column_config.TextColumn(width=60), **{c: st.column_config.TextColumn(help=t) for c, t in EXPLICACAO.items()}})
    if opiniao is not None:
        st.caption("Passe o mouse no título de cada coluna para ver o que ela diz. São estimativas: o prêmio real só sai no sorteio.")
    c1, c2 = st.columns(2)
    c1.download_button("Baixar em texto", texto_dos_jogos(a), f"jogos_{a['id']}.txt", "text/plain", icon=":material/download:", width="stretch", key=f"txt{a['id']}")
    c2.download_button("Baixar para Excel (CSV)", csv_dos_jogos(a), f"jogos_{a['id']}.csv", "text/csv", icon=":material/download:", width="stretch", key=f"csv{a['id']}")
    rep, fora = r["pares_com_em_comum"], r["dezenas_nao_usadas"]
    st.caption(f"Base até o concurso {r['ultimo_concurso']} ({r['ultima_data']}). Semente {r['semente']}. "
               f"Pares de jogos com 3 ou mais dezenas em comum: {rep['3'] + rep['4'] + rep['5']}. "
               f"Dezenas não usadas: {' '.join(f'{d:02d}' for d in fora) or 'nenhuma'}.")


# ---------------------------------------------------------------- páginas

FILTROS = {
    "usar_popularidade": "Dezenas pouco apostadas",
    "bloquear_senas_e_quinas": "Senas e quinas já sorteadas",
    "preferir_menos_quadras": "Menos quadras já sorteadas",
    "bloquear_pa_pg": "Progressões (PA e PG)",
    "usar_seguidos": "Números seguidos",
    "usar_ate_31": "Dezenas até 31",
    "usar_soma": "Soma",
    "usar_pares": "Pares e ímpares",
    "usar_linhas_colunas": "Linhas e colunas do volante",
    "usar_agrupamentos": "Agrupamentos do PHP",
}


def dinheiro(texto: str) -> str:
    """O Streamlit lê dois cifrões na mesma frase como fórmula."""
    return texto.replace("$", r"\$")


def resumo_dos_jogos(c: dict) -> str:
    partes = [f"{c[f'jogos_de_{k}']} {'jogo' if c[f'jogos_de_{k}'] == 1 else 'jogos'} de {k} dezenas" for k in PRECOS if c[f"jogos_de_{k}"]]
    return " + ".join(partes)


def custo_dos_jogos(c: dict) -> int:
    return sum(c[f"jogos_de_{k}"] * PRECOS[k] for k in PRECOS)


def bloco_filtro(c: dict, v: dict, campo: str, ajuda: str, chave: str, ajustes=None) -> None:
    """Um filtro: botão de ligar, explicação e, se houver, os limites dele."""
    with st.container(border=True):
        v[campo] = st.toggle(f"**{FILTROS[campo]}**", c[campo], key=f"{chave}{campo}")
        st.caption(ajuda)
        if ajustes:
            ajustes(not v[campo])


CONCURSOS = {"virada": "Mega da Virada", "comum": "Mega-Sena comum"}
OBJETIVOS = {"equilibrio": "Equilíbrio", "frequencia": "Ganhar mais vezes", "recuperar": "Recuperar o gasto"}


def um_em(chance: float) -> str:
    return f"1 em {milhar(1 / chance)}" if chance else "quase zero"


def pagina_sugerir() -> None:
    st.title("Sugerir divisão")
    st.write("Diga quanto quer gastar e em qual concurso. A ferramenta compara as divisões possíveis e só gera os jogos depois que você aprovar.")
    c = pedir("GET", "/configuracao")
    if c is None:
        return
    with st.form("sugerir"):
        x, y, z = st.columns([2, 3, 2], vertical_alignment="bottom")
        orcamento = x.number_input("Orçamento (R\\$)", 6, 100_000, 300, step=50)
        concurso = y.segmented_control("Concurso", list(CONCURSOS), format_func=CONCURSOS.get, default="virada", required=True)
        maximo = z.number_input("Máximo de jogos", 1, 500, 200, help="Quantos jogos você aceita registrar na Caixa.")
        pediu = st.form_submit_button("Ver sugestões", type="primary")
    if pediu:
        st.session_state.pop("sugestao", None)
        with st.spinner("Comparando as divisões..."):
            if r := pedir("POST", "/recomendacao", json={"orcamento": orcamento, "concurso": concurso, "maximo_jogos": maximo}):
                st.session_state["sugestao"] = {"r": r, "config": c}
    ligados = [nome for campo, nome in FILTROS.items() if c[campo]]
    s = st.session_state.get("sugestao")
    if s and s["config"] != c:  # os filtros mudaram: a sugestão antiga não vale mais
        del st.session_state["sugestao"]
        s = None
        st.info("Os filtros mudaram. Peça a sugestão de novo.")
    if s:
        mostrar_sugestao(s["r"], c)
    st.caption(f"Filtros que serão usados: {', '.join(ligados) or 'nenhum'}.")
    st.page_link(PAGINA_CONFIGURAR, label="Mudar filtros", icon=":material/tune:")


def mostrar_sugestao(r: dict, c: dict) -> None:
    opcoes = r["opcoes"]
    st.subheader(dinheiro(f"{reais(r['orcamento'])} na {CONCURSOS[r['concurso']]}"))
    if len(opcoes) == 1:
        st.write("Esta divisão é a melhor nos três critérios: equilíbrio, frequência e recuperar o gasto.")
    for i, o in enumerate(opcoes):
        lotes = {int(k): q for k, q in o["lotes"].items()}
        quantos = {f"jogos_de_{k}": lotes.get(k, 0) for k in PRECOS}
        with st.container(border=True):
            titulo = " e ".join(OBJETIVOS[x] for x in o["objetivos"]) if len(opcoes) > 1 else "Melhor divisão"
            st.markdown(f"**{titulo}**" + ("  :green-badge[Recomendada]" if i == 0 else ""))
            st.markdown(dinheiro(f"#### {resumo_dos_jogos(quantos)}"))
            x, y, z = st.columns([3, 3, 5])
            x.metric("Algum prêmio", um_em(o["chance_premio"]))
            y.metric("Recuperar o gasto", um_em(o["chance_recuperar"]), help="Ganhar pelo menos o valor apostado.")
            z.metric("Sena", f"1 em {milhar(o['sena_1_em'])}")
            sobra = r["orcamento"] - o["custo"]
            st.caption(dinheiro(f"{o['quantidade']} {'jogo' if o['quantidade'] == 1 else 'jogos'} para registrar, {reais(o['custo'])}" + (f" (sobram {reais(sobra)})" if sobra else "") + "."
                                + (f" Depende de a quadra pagar pelo menos {reais(o['quadra_minima'])}; a estimativa é {reais(r['premio_quadra'])}." if o["quadra_minima"] and o["quadra_minima"] > 0.8 * r["premio_quadra"] else "")))
            if st.button("Aprovar e gerar", type="primary" if i == 0 else "secondary", key=f"aprovar{i}"):
                config = {**c, **quantos, "orcamento_maximo": r["orcamento"]}
                nome = f"{CONCURSOS[r['concurso']]} – {datetime.now(ZoneInfo('America/Sao_Paulo')):%d/%m %H:%M}"
                with st.spinner("Gerando os jogos. Pode levar até um minuto e meio."):
                    a = pedir("POST", "/apostas", json={"nome": nome, "config": config})
                if a:
                    st.session_state["aposta_id"] = a["id"]
                    st.session_state["aposta_ok"] = f"{a['resumo']['quantidade']} jogos gerados e salvos."
                    del st.session_state["sugestao"]
                    st.switch_page(PAGINA_APOSTAS)
    if len(opcoes) > 1:
        st.caption("Equilíbrio é a divisão com mais chance de recuperar o gasto entre as que mantêm pelo menos 60% da maior chance de algum prêmio.")
    if r["tamanhos_sem_jogos"]:
        st.caption(f"Ficaram fora os jogos de {', '.join(map(str, r['tamanhos_sem_jogos']))} dezenas: os filtros salvos quase não deixam passar nenhum.")
    media = max(o["retorno_medio"] for o in opcoes)
    perde = 1 - max(o["chance_premio"] for o in opcoes)
    st.warning(dinheiro(f"O mais provável é perder tudo: {percentual(perde, 0) if perde < .995 else 'mais de 99%'} de chance, mesmo na opção que mais ganha. "
                        f"Em média, quadras e quinas devolvem {reais(media, 0 if media >= 10 else 2)}. A chance da sena só depende do valor apostado."))
    st.caption(dinheiro(f"Prêmios usados: quadra de {reais(r['premio_quadra'])} e quina de {reais(r['premio_quina'])}, {r['origem_dos_premios']}. O valor real só sai no sorteio."))


def pagina_configurar() -> None:
    st.title("Configurar jogos")
    c = pedir("GET", "/configuracao")
    if c is None:
        return
    if aviso := st.session_state.pop("config_ok", ""):
        st.toast(aviso)
    n = f"cfg{st.session_state.setdefault('cfg_versao', 0)}_"  # muda ao restaurar, para os campos recomeçarem
    v = dict(c)

    st.subheader("Quantidade")
    a, b = st.columns([3, 2], vertical_alignment="bottom")
    tamanhos = a.pills("Dezenas por jogo", list(PRECOS), selection_mode="multi", default=[k for k in PRECOS if c[f"jogos_de_{k}"]], key=n + "tam",
                       help="Marque mais de um tamanho para misturar. " + ", ".join(f"{k} = {reais(p)}" for k, p in PRECOS.items()).replace("$", r"\$") + " por jogo.")
    v["orcamento_maximo"] = b.number_input("Orçamento (R\\$)", 6, 1_000_000, c["orcamento_maximo"], step=50, key=n + "orc")
    for k in PRECOS:
        v[f"jogos_de_{k}"] = 0
    if tamanhos:
        for coluna, k in zip(st.columns(max(3, len(tamanhos))), sorted(tamanhos)):
            v[f"jogos_de_{k}"] = coluna.number_input(f"Jogos de {k} dezenas", 1, LIMITES[k], c[f"jogos_de_{k}"] or 1, key=f"{n}q{k}")
    custo, total = custo_dos_jogos(v), sum(v[f"jogos_de_{k}"] for k in PRECOS)
    sobra = v["orcamento_maximo"] - custo
    valido = 0 < total <= 500 and sobra >= 0
    if not total:
        st.warning("Escolha pelo menos um tamanho de jogo.")
    elif total > 500:
        st.warning(f"São {total} jogos. O máximo é 500 por geração.")
    elif sobra < 0:
        st.warning(dinheiro(f"**{resumo_dos_jogos(v)}: {reais(custo)}.** Passa do orçamento em {reais(-sobra)}."))
    else:
        st.markdown(dinheiro(f"**{resumo_dos_jogos(v)}: {reais(custo)}.** Sobram {reais(sobra)} do orçamento."))

    st.subheader("Filtros")
    st.caption("Nenhum filtro aumenta a chance de acertar. Eles mudam quais jogos saem e, em alguns casos, o valor do prêmio.")
    lugar_previa = st.empty()

    def pop(d):
        v["percentual"] = st.slider("Aceitar só os menos populares (%)", 5, 100, c["percentual"], disabled=d, key=n + "pct")

    def seguidos(d):
        v["maximo_seguidos"] = st.number_input("Máximo de seguidos", 1, 9, c["maximo_seguidos"], disabled=d, key=n + "seg")

    def ate31(d):
        v["maximo_ate_31"] = st.number_input("Máximo de dezenas até 31", 0, 10, c["maximo_ate_31"], disabled=d, key=n + "a31")

    def soma(d):
        v["soma_minima"], v["soma_maxima"] = st.slider("Soma aceita", 21, 345, (c["soma_minima"], c["soma_maxima"]), disabled=d, key=n + "soma")

    def pares(d):
        v["minimo_pares"], v["maximo_pares"] = st.slider("Pares aceitos no jogo", 0, 10, (c["minimo_pares"], c["maximo_pares"]), disabled=d, key=n + "pares")

    def linhas(d):
        x, y = st.columns(2)
        v["maximo_por_linha"] = x.number_input("Máximo por linha", 1, 10, c["maximo_por_linha"], disabled=d, key=n + "lin")
        v["maximo_por_coluna"] = y.number_input("Máximo por coluna", 1, 6, c["maximo_por_coluna"], disabled=d, key=n + "col")

    esquerda, direita = st.columns(2)
    with esquerda:
        bloco_filtro(c, v, "usar_popularidade", "O que mais conta: tende a dividir o prêmio com menos gente.", n, pop)
        bloco_filtro(c, v, "usar_soma", "Confere todos os grupos de 6 dezenas dentro do jogo.", n, soma)
        bloco_filtro(c, v, "usar_pares", "Limita quantas dezenas pares o jogo pode ter.", n, pares)
        bloco_filtro(c, v, "bloquear_pa_pg", "Recusa 6 dezenas em progressão, como 05 10 15 20 25 30.", n)
        bloco_filtro(c, v, "usar_agrupamentos", "No máximo uma dezena de cada par: 01-03, 02-04, 05-07… (linhas) e 01-60, 02-59, 03-58… (colunas).", n)
    with direita:
        bloco_filtro(c, v, "bloquear_senas_e_quinas", "Recusa jogo que contenha uma sena ou quina de concurso passado.", n)
        bloco_filtro(c, v, "preferir_menos_quadras", "Só desempata: prefere o jogo com menos quadras já sorteadas.", n)
        bloco_filtro(c, v, "usar_seguidos", "21 22 23 são 3 seguidos.", n, seguidos)
        bloco_filtro(c, v, "usar_ate_31", "Evita jogos com cara de data. Também ajuda um pouco no valor do prêmio.", n, ate31)
        bloco_filtro(c, v, "usar_linhas_colunas", "Evita dezenas amontoadas no volante.", n, linhas)
    with st.expander("Avançado"):
        x, y = st.columns(2)
        v["candidatos"] = x.number_input("Candidatos por jogo", 10, 2000, c["candidatos"], step=50, key=n + "cand", help="Mais candidatos espalham melhor as dezenas, mas demoram mais.")
        v["semente"] = y.number_input("Semente", 0, 999_999_999, c["semente"], key=n + "sem", help="0 gera jogos diferentes a cada vez. Outro número repete o mesmo resultado.")

    possivel = valido
    if valido:
        with lugar_previa.container():
            if r := pedir("POST", "/configuracao/previa", json=v):
                taxas = {int(k): t for k, t in r["aprovacao"].items()}
                zerados = [k for k, t in taxas.items() if t == 0]
                possivel = not zerados
                if zerados:
                    st.error(f"Com estes filtros, nenhum jogo de {' ou '.join(map(str, sorted(zerados)))} dezenas passa. Afrouxe ou desligue algum.")
                else:
                    st.info("De cada 1.000 jogos ao acaso, passam: " + "; ".join(f"**{f'{1000 * t:.1f}'.replace('.', ',') if t < .01 else milhar(1000 * t)}** de {k} dezenas" for k, t in sorted(taxas.items())) + ".")

    st.write("")
    x, y, z = st.columns(3)
    gerar_ja = x.button("Salvar e gerar", type="primary", disabled=not possivel, width="stretch")
    if gerar_ja or y.button("Só salvar", disabled=not valido, width="stretch"):
        if pedir("PUT", "/configuracao", json=v):
            if gerar_ja:
                st.session_state["gerar_ja"] = True
                st.switch_page(PAGINA_GERAR)
            st.session_state["config_ok"] = "Configuração salva."
            st.rerun()
    if z.button("Restaurar original", width="stretch"):
        if pedir("DELETE", "/configuracao"):
            st.session_state["cfg_versao"] += 1
            st.session_state["config_ok"] = "Valores originais restaurados."
            st.rerun()
    if v != c:
        st.caption("Há mudanças ainda não salvas.")


def pagina_gerar() -> None:
    st.title("Gerar jogos")
    c = pedir("GET", "/configuracao")
    if c is None:
        return
    ligados = [nome for campo, nome in FILTROS.items() if c[campo]]
    desligados = [nome for campo, nome in FILTROS.items() if not c[campo]]
    with st.container(border=True):
        st.markdown(dinheiro(f"**{resumo_dos_jogos(c)}: {reais(custo_dos_jogos(c))}**"))
        st.caption(f"Filtros ligados: {', '.join(ligados) or 'nenhum'}." + (f"  \nDesligados: {', '.join(desligados)}." if desligados else ""))
        st.page_link(PAGINA_CONFIGURAR, label="Mudar configuração", icon=":material/tune:")
    nome = st.text_input("Nome (opcional)", max_chars=80, placeholder="Mega da Virada", key="nome")
    clicou = st.button("Gerar jogos", type="primary")
    if st.session_state.pop("gerar_ja", False) or clicou:
        st.session_state.pop("gerada", None)
        with st.spinner("Gerando os jogos. Pode levar até um minuto e meio."):
            if r := pedir("POST", "/apostas", json={"nome": nome}):
                st.session_state["gerada"] = r
                st.session_state["aposta_id"] = r["id"]
    if a := st.session_state.get("gerada"):
        st.divider()
        st.subheader(a["nome"])
        st.caption("Já está salvo em Minhas apostas.")
        mostrar_aposta(a)


@st.dialog("Apagar aposta")
def confirmar_apagar(a: dict) -> None:
    st.write(f"Apagar a aposta {a['id']}, **{a['nome']}**? Não dá para desfazer.")
    x, y = st.columns(2)
    if x.button("Apagar", type="primary", width="stretch"):
        try:
            chamar("DELETE", f"/apostas/{a['id']}")
        except ErroApi as e:
            st.error(str(e))
            return
        if (st.session_state.get("gerada") or {}).get("id") == a["id"]:
            del st.session_state["gerada"]
        st.rerun()
    if y.button("Cancelar", width="stretch"):
        st.rerun()


def pagina_apostas() -> None:
    st.title("Minhas apostas")
    if aviso := st.session_state.pop("aposta_ok", ""):
        st.success(aviso)
    lista = pedir("GET", "/apostas", params={"limite": 200})
    if lista is None:
        return
    if not lista:
        st.info("Nenhuma aposta salva. Use a página Gerar jogos.")
        return
    # o número na frente é obrigatório: o seletor confunde opções com o mesmo texto
    nomes = {a["id"]: f"{a['id']} – {a['nome']} ({reais(a['resumo']['custo'])}){' – registrada' if a['registrada'] else ''}" for a in lista}
    ids = list(nomes)
    atual = st.session_state.get("aposta_id")
    escolhida = st.session_state["aposta_id"] = st.selectbox("Aposta", ids, index=ids.index(atual) if atual in ids else 0, format_func=nomes.get)
    a = pedir("GET", f"/apostas/{escolhida}")
    if a is None:
        return
    st.caption(f"Criada em {quando(a['criado_em'])}")
    mostrar_aposta(a)
    with st.form(f"editar{a['id']}"):
        nome = st.text_input("Nome", a["nome"], max_chars=80)
        observacao = st.text_area("Observação", a["observacao"], max_chars=2000)
        registrada = st.checkbox("Já registrei na Caixa", a["registrada"])
        salvou = st.form_submit_button("Salvar alterações")
    if salvou:
        if not nome.strip():
            st.error("O nome não pode ficar em branco.")
        elif pedir("PATCH", f"/apostas/{a['id']}", json={"nome": nome, "observacao": observacao, "registrada": registrada}):
            st.toast("Alterações salvas.")
            st.rerun()
    if st.button("Apagar aposta", icon=":material/delete:"):
        confirmar_apagar(a)


def pagina_sorteios() -> None:
    st.title("Sorteios")
    if aviso := st.session_state.pop("sorteios_ok", ""):
        st.success(aviso)
    if r := pedir("GET", "/sorteios"):
        u = r["ultimos"][0]
        st.write(f"A base vai até o concurso **{u['concurso']}**, de {u['data']}.")
        lista(["Concurso", "Data", "Dezenas"], [[str(x["concurso"]), x["data"], bolas(x["dezenas"])] for x in r["ultimos"]], 2)
    if not st.session_state["conta"]["admin"]:
        st.caption("Só administradores atualizam a base, porque ela vale para todos.")
        return
    st.subheader("Atualizar")
    st.write("Baixe a planilha de resultados da Mega-Sena no site da Caixa e envie aqui. Isso também atualiza os dados que o modelo usa. Se ela tiver algum problema, a base atual continua valendo.")
    arquivo = st.file_uploader("Planilha da Caixa (.xlsx)", type="xlsx")
    if st.button("Atualizar base", type="primary", disabled=arquivo is None):
        with st.spinner("Lendo a planilha..."):
            r = pedir("PUT", "/sorteios", files={"planilha": (arquivo.name, arquivo.getvalue())})
        if r:
            st.session_state["sorteios_ok"] = f"Base atualizada até o concurso {r['total']}."
            st.rerun()


def pagina_inicio() -> None:
    st.title("Bem-vindo ao Gerador Mega-Sena")
    st.write("Um app para montar jogos da Mega-Sena e da Mega da Virada com critério, em vez de escolher dezenas no palpite.")
    with st.container(border=True):
        st.markdown("**O objetivo**")
        st.markdown("Ganhar mais **quando acertar**. Muita gente aposta em datas e números da sorte. Quando saem essas dezenas, o prêmio é dividido com mais pessoas. "
                    "O app procura jogos que pouca gente faz e espalha bem as dezenas entre eles.")
    st.subheader("Como usar")
    passos = [
        ("1. Defina os filtros", "Escolha o que aceitar nos jogos: dezenas pouco apostadas, soma, pares, agrupamentos. Já vem tudo pronto; mude só se quiser.", PAGINA_CONFIGURAR, "Configurar jogos"),
        ("2. Diga quanto quer gastar", "O app compara as divisões entre jogos de 6 a 10 dezenas e recomenda uma. Ao aprovar, ele gera e salva os jogos.", PAGINA_SUGERIR, "Sugerir divisão"),
        ("3. Veja a opinião do modelo", "Em cada aposta salva, o modelo estima quais jogos são mais disputados e quanto cada prêmio tende a pagar.", PAGINA_APOSTAS, "Minhas apostas"),
        ("4. Aposte na Caixa", "O app não faz a aposta. Baixe a lista, registre os jogos nos canais oficiais e marque aqui como registrada.", PAGINA_APOSTAS, "Baixar os jogos"),
    ]
    for titulo, texto, pagina, rotulo in passos:
        with st.container(border=True):
            x, y = st.columns([5, 2], vertical_alignment="center")
            x.markdown(f"**{titulo}**  \n{texto}")
            y.page_link(pagina, label=rotulo, icon=":material/arrow_forward:")
    st.subheader("Também dá para")
    st.page_link(PAGINA_CONFERIR, label="**Conferir um jogo seu:** como ele teria ido em todos os concursos e o que o modelo acha dele", icon=":material/fact_check:")
    st.page_link(PAGINA_MODELO, label="**Entender o modelo:** para que servem as estimativas e como ele foi escolhido", icon=":material/neurology:")
    st.subheader("O que ele não faz")
    st.warning("Nenhum método aumenta a chance de acertar: jogos com a mesma quantidade de dezenas têm a mesma chance. Em média, a loteria devolve menos do que se aposta. Jogue só o que não faz falta.")
    st.subheader("Quem fez")
    x, y = st.columns(2)
    with x.container(border=True):
        st.markdown("**Antonio Gustavo**  \nIdeia original, regras e filtros do primeiro gerador")
    with y.container(border=True):
        st.markdown("**Lucas Cardoso de Menezes**  \nAnálise dos dados, app e modelo")
    st.caption(AVISO)


def ler_dezenas(texto: str) -> list[int]:
    """Aceita espaço, vírgula, traço ou ponto entre as dezenas."""
    return [int(x) for x in re.findall(r"\d+", texto)]


def pagina_conferir() -> None:
    st.title("Conferir um jogo")
    st.write("Digite um jogo para ver como ele teria ido em todos os concursos já sorteados e o que o modelo acha dele. Nada é salvo.")
    with st.form("conferir"):
        texto = st.text_input("Dezenas", placeholder="05 12 23 34 45 56", max_chars=100, help="De 6 a 20 dezenas, de 01 a 60, separadas por espaço ou vírgula.")
        virada = datetime.now(ZoneInfo("America/Sao_Paulo")).month == 12
        concurso = concurso_da_opiniao("virada" if virada else "comum", "conferir_concurso")
        pediu = st.form_submit_button("Conferir", type="primary")
    if pediu:
        st.session_state.pop("conferencia", None)
        if not (dezenas := ler_dezenas(texto)):
            st.error("Digite as dezenas do jogo.")
        elif r := pedir("POST", "/jogos/conferencia", json={"dezenas": dezenas, "concurso": concurso}):
            st.session_state["conferencia"] = {**r, "concurso": concurso}
    if r := st.session_state.get("conferencia"):
        mostrar_conferencia(r)


def mostrar_conferencia(r: dict) -> None:
    o, acaso, k = r["opiniao"], r["ao_acaso"], len(r["dezenas"])
    st.html(bolas(r["dezenas"], grande=True))
    st.caption(dinheiro(f"{k} dezenas, {reais(r['preco'])}. Chance da sena: 1 em {milhar(r['sena_1_em'])}, igual à de qualquer jogo de {k} dezenas."))

    st.subheader("O que o modelo acha")
    nivel = o["melhor_que"]
    lado, parte = ("menos", nivel) if nivel >= .5 else ("mais", 1 - nivel)
    frase = f"**{parecer(o)}.** Este jogo é {lado} disputado que {'quase todos os' if parte >= .995 else f'{percentual(parte, 0)} dos'} jogos ao acaso."
    (st.success if nivel >= .6 else st.info if nivel >= .4 else st.warning)(frase)
    x, y = st.columns(2)
    for coluna, faixa in ((x, "quadra"), (y, "quina")):
        v, base = o[f"premio_{faixa}"], acaso[f"premio_{faixa}"]
        coluna.metric(f"{faixa.capitalize()}, se acertar", dinheiro(reais(v)), f"{percentual(v / base - 1, 0, True)} ante um jogo ao acaso", help=dinheiro(f"Um jogo ao acaso: {reais(base)}."))
    st.caption(f"Estimativa para a {CONCURSOS[r['concurso']]}. " + ("Em jogos de 7 ou mais dezenas, vale a média dos grupos de 6." if k > 6 else ""))
    st.page_link(PAGINA_MODELO, label="Entenda o modelo", icon=":material/neurology:")

    st.subheader(f"Como teria ido em {milhar(r['concursos'])} concursos")
    nomes = {6: "Sena", 5: "Quina", 4: "Quadra", 3: "3 acertos"}
    for coluna, f in zip(st.columns(4), r["faixas"]):
        esperado = f["esperado"]
        media = "quase zero" if esperado < .005 else f"{esperado:.{0 if esperado >= 20 else 1 if esperado >= 1 else 2}f}".replace(".", ",")
        coluna.metric(nomes[f["acertos"]], milhar(f["vezes"]))
        coluna.caption(f"Média: {media}")
    st.caption("Média é o que um jogo qualquer do mesmo tamanho teria feito. Ter ido bem ou mal no passado não muda a chance no próximo sorteio.")
    if r["premiados"]:
        lista(["Concurso", "Data", "Sorteadas", "Acertos", "Prêmio da época"],
              [[str(p["concurso"]), p["data"], bolas(p["sorteadas"], set(r["dezenas"])), str(p["acertos"]), reais(p["premio"])] for p in r["premiados"]], 2)
    else:
        st.write("Este jogo nunca teria feito quadra, quina ou sena.")

    st.subheader("Seus filtros")
    if r["reprovado_em"]:
        st.write(f"O gerador não criaria este jogo com a sua configuração. Ele não passa em: **{', '.join(FILTROS[f] for f in r['reprovado_em'])}**.")
    else:
        st.write("Este jogo passa em todos os filtros da sua configuração.")


def pagina_modelo() -> None:
    st.title("Entenda o modelo")
    r = pedir("GET", "/modelo")
    if r is None:
        return
    if aviso := st.session_state.pop("modelo_ok", ""):
        st.success(aviso)
    teste, algoritmos, admin = r["avaliacao"]["no_teste"], r["estudo"]["algoritmos"], st.session_state["conta"]["admin"]
    decimal = lambda v, casas=3: f"{v:.{casas}f}".replace(".", ",")

    st.subheader("Para que serve")
    st.markdown(PARA_QUE_SERVE)
    x, y = st.columns(2)
    with x.container(border=True):
        st.markdown("**Ajuda a**\n- escolher entre jogos com a mesma chance\n- achar os jogos da aposta que vale trocar\n- ter uma ideia de quanto a quadra e a quina pagariam")
    with y.container(border=True):
        st.markdown("**Não serve para**\n- prever as dezenas do próximo sorteio\n- aumentar a chance de acertar\n- estimar a sena: há poucos ganhadores no histórico")

    st.subheader("Como ler cada informação")
    st.markdown("| Informação | O que diz | Como usar |\n|---|---|---|\n"
                "| **Menos disputado que 90%** | De cada 100 jogos ao acaso, 90 atraem mais gente que o seu | Quanto maior, melhor. Use para comparar seus jogos |\n"
                "| **Menos gente** na quadra ou na quina | Chance de haver menos ganhadores que o normal, se as dezenas saírem | Acima de 50% é bom sinal |\n"
                "| **Ganhadores** | Quantas pessoas ganhariam para cada milhão de reais apostado | Quanto menor, melhor |\n"
                "| **Quadra e quina, se acertar** | Quanto o prêmio tende a pagar quando o seu jogo acerta | Compare com o valor de um jogo ao acaso |")

    st.subheader("Dá para confiar?")
    st.write("Testamos o modelo em concursos que ele não tinha visto. A pergunta era: este resultado teve menos ganhadores que o normal?")
    for coluna, faixa in zip(st.columns(2), ("quadra", "quina")):
        m = teste[faixa]
        with coluna.container(border=True):
            st.metric(f"Acertos na {faixa}", percentual(m["acuracia"], 0), help="No chute, seria perto de 50%.")
            st.caption(f"O valor previsto do prêmio erra cerca de {percentual(m['erro_premio'], 0)}. Sem olhar as dezenas, erraria {percentual(m['erro_premio_sem_modelo'], 0)}.")
    a, b = r["avaliacao"]["teste"]
    st.caption(f"Teste nos concursos {a} a {b}. {'Modelo original do app' if r['id'] == 0 else f'Versão {r['id']}'}, treinado com {milhar(r['concursos'])} concursos, até o {r['ultimo_concurso']}.")
    if n := r["concursos_novos"]:
        st.write(f"Nos {n['concursos']} concursos que saíram depois do treino, acertou {percentual(n['quadra']['acuracia'], 0)} na quadra e {percentual(n['quina']['acuracia'], 0)} na quina.")

    st.subheader("Como ele foi escolhido")
    st.markdown(f"Comparamos {len(algoritmos)} algoritmos em {r['estudo']['alvos']} perguntas. A escolhida foi a **regressão logística**:\n"
                "- teve a melhor posição média somando todas as perguntas;\n"
                "- foi quase tão bem no teste quanto no treino, sinal de que aprendeu em vez de decorar;\n"
                "- dá para explicar: cada característica do jogo soma ou tira pontos.")
    if r["documento"]:
        st.link_button("Abrir o documento com a comparação completa", r["documento"], icon=":material/description:", type="primary")
    elif admin:
        st.warning("Falta informar o endereço do documento. Cole o link abaixo e o botão aparece aqui para todos.")
    else:
        st.caption("O documento com a comparação completa ainda não foi publicado.")
    if admin:
        with st.expander("Endereço do documento", expanded=not r["documento"]):
            with st.form("documento"):
                endereco = st.text_input("Link do PDF no GitHub", r["documento"], placeholder="https://github.com/usuario/repositorio/blob/main/Documento.pdf")
                salvou = st.form_submit_button("Salvar link")
            if salvou and pedir("PUT", "/modelo/documento", json={"endereco": endereco}) is not None:
                st.session_state["modelo_ok"] = "Link do documento salvo." if endereco.strip() else "Link do documento removido."
                st.rerun()
    with st.expander("Ver as notas dos algoritmos"):
        st.dataframe(pd.DataFrame({
            "Lugar": [x["lugar"] for x in algoritmos], "Algoritmo": [x["algoritmo"] for x in algoritmos], "Posição média": [decimal(x["posicao_media"], 1) for x in algoritmos],
            **{f"{f.capitalize()}: {e}": [decimal(x[f][e]) for x in algoritmos] for f in ("quadra", "quina") for e in ("treino", "teste")}}), hide_index=True, width="stretch", height=35 * len(algoritmos) + 38)
        st.caption("A nota vai de 0,5 (chute) a 1 (acerta sempre); o nome técnico é AUC. Posição média: colocação média nas perguntas do estudo, por isso menor é melhor. "
                   "SVM e TabM têm nota um pouco maior no teste destas duas perguntas, mas dentro da margem de erro, e decoraram mais o treino.")
    with st.expander("Como funciona por dentro"):
        st.markdown("1. Cada jogo vira 112 características, todas calculadas com os sorteios da Caixa.\n"
                    "2. O modelo aprendeu quais delas aparecem quando há muitos ou poucos ganhadores por real apostado.\n"
                    "3. Ele soma os pontos do jogo e devolve uma chance de 0% a 100%, uma para a quadra e outra para a quina.\n"
                    "4. Uma segunda conta, a regressão de Poisson, estima quantos ganhadores a combinação atrai. O prêmio é a parte da arrecadação reservada à faixa, dividida por eles.\n"
                    "5. Em jogos de 7 ou mais dezenas, vale a média dos grupos de 6.")
        exemplos = {"As 60 dezenas": "quais números estão no jogo", "Desenho do jogo": "soma, pares, linhas, sequências, datas", "Histórico dos sorteios": "frequência, atraso, ciclos, duplas", "Dados do concurso": "acumulado, estimativa da Caixa, dia"}
        pesos = r["avaliacao"]["peso_dos_grupos"]
        st.write("O que mais pesa na opinião:")
        st.dataframe(pd.DataFrame({"Grupo": list(pesos), "O que inclui": [exemplos.get(g, "") for g in pesos], "Quanto a nota cai sem ele": [decimal(max(v, 0)) for v in pesos.values()]}), hide_index=True, width="stretch")
    if admin:
        atualizar_modelo(r)


def atualizar_modelo(r: dict) -> None:
    st.subheader("Atualizar o modelo")
    novos = r["base_ate"] - r["ultimo_concurso"]
    st.write("As 112 características se atualizam sozinhas quando a planilha da Caixa é enviada em Sorteios. Já o que o modelo aprendeu só muda quando você treina uma versão nova e escolhe usá-la. A cada 100 concursos, cerca de 8 meses, é suficiente.")
    st.caption("Não há concurso novo desde o treino." if novos <= 0 else f"{'Há 1 concurso novo' if novos == 1 else f'Há {novos} concursos novos'} desde o treino.")
    versoes = pedir("GET", "/modelo/versoes")
    if versoes is None:
        return
    if st.button("Treinar nova versão", disabled=r["base_ate"] in [v["ultimo_concurso"] for v in versoes]):
        with st.spinner("Treinando e medindo..."):
            v = pedir("POST", "/modelo/versoes")
        if v:
            st.session_state["modelo_ok"] = f"Versão {v['id']} treinada. Compare as notas em Atualizar o modelo e escolha qual usar."
            st.rerun()
    for v in versoes:
        with st.container(border=True):
            x, y = st.columns([4, 1], vertical_alignment="center")
            x.markdown(f"**{'Original do app' if v['id'] == 0 else f'Versão {v['id']}'}**" + (" :green-badge[Em uso]" if v["ativo"] else ""))
            m = v["avaliacao"]["no_teste"]
            x.caption(f"Até o concurso {v['ultimo_concurso']}, {quando(v['criado_em'])}. Nota no teste: quadra {f'{m['quadra']['auc']:.3f}'.replace('.', ',')}, quina {f'{m['quina']['auc']:.3f}'.replace('.', ',')}.")
            if not v["ativo"] and y.button("Usar", key=f"usar{v['id']}", width="stretch"):
                if pedir("PUT", f"/modelo/versoes/{v['id']}"):
                    st.session_state["modelo_ok"] = "Versão trocada."
                    st.rerun()


@st.dialog("Apagar usuário")
def confirmar_apagar_usuario(u: dict) -> None:
    st.write(f"Apagar **{u['usuario']}**? Não dá para desfazer.")
    x, y = st.columns(2)
    if x.button("Apagar", type="primary", width="stretch"):
        if tentar("DELETE", f"/usuarios/{u['id']}"):
            st.session_state["usuarios_ok"] = f"{u['usuario']} foi apagado."
            st.rerun()
    if y.button("Cancelar", width="stretch"):
        st.rerun()


def tentar(metodo: str, caminho: str, **kw) -> bool:
    """Para chamadas sem resposta: diz se deu certo e mostra o erro se não deu."""
    try:
        chamar(metodo, caminho, **kw)
        return True
    except SessaoExpirada as e:
        sair(str(e))
    except ErroApi as e:
        st.error(str(e))
    return False


def pagina_usuarios() -> None:
    st.title("Usuários")
    if aviso := st.session_state.pop("usuarios_ok", ""):
        st.success(aviso)
    if novo := st.session_state.get("senha_nova"):
        with st.container(border=True):
            st.markdown(f"**Senha temporária de {novo['usuario']}**")
            st.code(novo["senha_temporaria"], language=None)
            st.caption("Copie e envie para a pessoa: ela não aparece de novo. No primeiro acesso, o app pede uma senha nova.")
            if st.button("Já copiei"):
                del st.session_state["senha_nova"]
                st.rerun()

    st.subheader("Novo usuário")
    with st.form("novo_usuario", clear_on_submit=True):
        nome = st.text_input("Usuário", max_chars=60, help="Letras sem acento, números, ponto, hífen, _ ou @. Pode ser o e-mail.")
        admin = st.checkbox("Administrador", help="Pode criar e alterar usuários e atualizar os sorteios.")
        criou = st.form_submit_button("Criar usuário", type="primary")
    if criou and not nome.strip():
        st.error("Preencha o nome do usuário.")
    elif criou:
        if r := pedir("POST", "/usuarios", json={"usuario": nome, "admin": admin}):
            st.session_state["senha_nova"] = r
            st.session_state["usuarios_ok"] = f"Usuário {r['usuario']} criado."
            st.rerun()

    lista = pedir("GET", "/usuarios")
    if lista is None:
        return
    st.subheader(f"Cadastrados ({len(lista)})")
    eu = st.session_state["conta"]["id"]
    for u in lista:
        with st.container(border=True):
            a, b = st.columns([4, 1], vertical_alignment="center")
            selos = [":blue-badge[Principal]"] if u["principal"] else [":blue-badge[Administrador]"] if u["admin"] else []
            selos += [] if u["ativo"] else [":gray-badge[Desativado]"]
            selos += [":orange-badge[Ainda não trocou a senha]"] if u["trocar_senha"] and u["ativo"] else []
            a.markdown(f"**{u['usuario']}** {' '.join(selos)}")
            a.caption(f"{u['apostas']} {'aposta salva' if u['apostas'] == 1 else 'apostas salvas'}. Criado em {quando(u['criado_em'])}.")
            if u["principal"] or u["id"] == eu:
                continue
            with b.popover("Alterar", width="stretch"):
                if st.button("Desativar acesso" if u["ativo"] else "Reativar acesso", key=f"ativo{u['id']}", width="stretch"):
                    if pedir("PATCH", f"/usuarios/{u['id']}", json={"ativo": not u["ativo"]}):
                        st.session_state["usuarios_ok"] = f"Acesso de {u['usuario']} {'desativado' if u['ativo'] else 'reativado'}."
                        st.rerun()
                if st.button("Tirar de administrador" if u["admin"] else "Tornar administrador", key=f"admin{u['id']}", width="stretch"):
                    if pedir("PATCH", f"/usuarios/{u['id']}", json={"admin": not u["admin"]}):
                        st.session_state["usuarios_ok"] = f"{u['usuario']} {'não é mais' if u['admin'] else 'agora é'} administrador."
                        st.rerun()
                if st.button("Gerar nova senha", key=f"senha{u['id']}", width="stretch", help="Para quem esqueceu a senha. A atual deixa de valer."):
                    if r := pedir("POST", f"/usuarios/{u['id']}/senha"):
                        st.session_state["senha_nova"] = r
                        st.rerun()
                if st.button("Apagar", key=f"apagar{u['id']}", width="stretch", disabled=u["apostas"] > 0, help="Quem tem apostas salvas não pode ser apagado; desative o acesso." if u["apostas"] else None):
                    confirmar_apagar_usuario(u)


if not (st.session_state.get("token") and st.session_state.get("conta")):
    tela_login()
elif st.session_state["conta"]["trocar_senha"]:
    tela_primeiro_acesso()
else:
    pagina = lambda funcao, titulo, icone, caminho, **kw: st.Page(funcao, title=titulo, icon=f":material/{icone}:", url_path=caminho, **kw)
    PAGINA_SUGERIR = pagina(pagina_sugerir, "Sugerir divisão", "lightbulb", "sugerir")
    PAGINA_CONFIGURAR = pagina(pagina_configurar, "Configurar jogos", "tune", "configurar")
    PAGINA_GERAR = pagina(pagina_gerar, "Gerar jogos", "casino", "gerar")
    PAGINA_APOSTAS = pagina(pagina_apostas, "Minhas apostas", "receipt_long", "apostas")
    PAGINA_CONFERIR = pagina(pagina_conferir, "Conferir um jogo", "fact_check", "conferir")
    PAGINA_MODELO = pagina(pagina_modelo, "Entenda o modelo", "neurology", "modelo")
    paginas = {
        "": [pagina(pagina_inicio, "Início", "home", "inicio", default=True)],
        "Apostar": [PAGINA_SUGERIR, PAGINA_CONFIGURAR, PAGINA_GERAR, PAGINA_APOSTAS],
        "Consultar": [PAGINA_CONFERIR, PAGINA_MODELO, pagina(pagina_sorteios, "Sorteios", "table_rows", "sorteios")],
    }
    if st.session_state["conta"]["admin"]:
        paginas["Administrar"] = [pagina(pagina_usuarios, "Usuários", "group", "usuarios")]
    atual = st.navigation(paginas)
    menu_do_usuario()
    atual.run()
