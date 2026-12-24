"""Front do gerador. Não calcula nada: tudo passa pela API."""

import csv
import io
from datetime import datetime
from zoneinfo import ZoneInfo

import pandas as pd
import streamlit as st

from front.cliente import ErroApi, SessaoExpirada, carregar_segredos, chamar
from nucleo.config import LIMITES, PRECOS

st.set_page_config(page_title="Gerador Mega-Sena", page_icon=":material/casino:", layout="centered")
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
    st.title("Gerador Mega-Sena")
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


def mostrar_aposta(a: dict) -> None:
    r = a["resumo"]
    c1, c2, c3, c4 = st.columns([2, 3, 3, 5])
    c1.metric("Jogos", r["quantidade"])
    c2.metric("Custo", reais(r["custo"]))
    c3.metric("Algum prêmio", f"1 em {milhar(r['premio_1_em'])}" if r["premio_1_em"] else "–", help="Chance de pelo menos uma quadra, por simulação de 300 mil sorteios.")
    c4.metric("Sena", f"1 em {milhar(r['sena_1_em'])}", help="A chance da sena só depende do valor apostado, não das dezenas escolhidas.")
    tabela = pd.DataFrame({"Jogo": [f"{i:03d}" for i in range(1, len(a["jogos"]) + 1)], "Dezenas": ["  ".join(f"{d:02d}" for d in j) for j in a["jogos"]],
                           "Preço": [reais(PRECOS[len(j)]) for j in a["jogos"]]})
    st.dataframe(tabela, hide_index=True, width="stretch", height=min(36 * len(tabela) + 38, 520),
                 column_config={"Jogo": st.column_config.TextColumn(width=60), "Preço": st.column_config.TextColumn(width=80)})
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
    "usar_linhas_colunas": "Linhas e colunas",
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
        st.dataframe(pd.DataFrame({"Concurso": [str(x["concurso"]) for x in r["ultimos"]], "Data": [x["data"] for x in r["ultimos"]],
                                   "Dezenas": ["  ".join(f"{d:02d}" for d in x["dezenas"]) for x in r["ultimos"]]}), hide_index=True, width="stretch")
    if not st.session_state["conta"]["admin"]:
        st.caption("Só administradores atualizam a base, porque ela vale para todos.")
        return
    st.subheader("Atualizar")
    st.write("Baixe a planilha de resultados da Mega-Sena no site da Caixa e envie aqui. Se ela tiver algum problema, a base atual continua valendo.")
    arquivo = st.file_uploader("Planilha da Caixa (.xlsx)", type="xlsx")
    if st.button("Atualizar base", type="primary", disabled=arquivo is None):
        with st.spinner("Lendo a planilha..."):
            r = pedir("PUT", "/sorteios", files={"planilha": (arquivo.name, arquivo.getvalue())})
        if r:
            st.session_state["sorteios_ok"] = f"Base atualizada até o concurso {r['total']}."
            st.rerun()


def pagina_teste() -> None:
    st.title("Testar o método")
    st.write("Compara o gerador com jogos ao acaso nos últimos 1.000 concursos. Em cada etapa, as regras só conhecem os sorteios anteriores. Usa os filtros salvos em Configurar jogos.")
    k = st.segmented_control("Dezenas por jogo", [6, 7, 8], default=7, required=True)
    if st.button("Rodar teste", type="primary"):
        with st.spinner("Testando..."):
            r = pedir("POST", "/testes", json={"dezenas_por_jogo": k})
        if r:
            st.session_state["teste"] = r
    if r := st.session_state.get("teste"):
        a, b = st.columns(2)
        ganho = lambda v: percentual(v, 0, True) if v is not None else "–"
        a.metric("Prêmio médio da quadra", ganho(r["ganho_premio_quadra"]), help="Gerador comparado com jogos ao acaso.")
        b.metric("Prêmio médio da quina", ganho(r["ganho_premio_quina"]), help="Há poucas quinas no teste, então este número oscila mais.")
        st.dataframe(pd.DataFrame({"": ["Gerador", "Ao acaso", "Esperado pela matemática"],
                                   "Quadras": [milhar(r["gerador"]["quadras"]), milhar(r["acaso"]["quadras"]), milhar(r["quadras_esperadas"])],
                                   "Quinas": [milhar(r["gerador"]["quinas"]), milhar(r["acaso"]["quinas"]), "–"]}), hide_index=True, width="stretch")
        st.caption(f"Concursos {r['concurso_inicial']} a {r['concurso_final']}, jogos de {r['dezenas_por_jogo']} dezenas, {milhar(r['conferencias'])} conferências de cada tipo. "
                   "A quantidade de acertos deve ficar parecida; o que muda é o valor do prêmio.")


def pagina_conta() -> None:
    conta = st.session_state["conta"]
    st.title("Minha conta")
    st.write(f"Usuário: **{conta['usuario']}**" + (" (administrador)" if conta["admin"] else ""))
    if conta["principal"]:
        st.info("Este é o administrador principal. A senha dele fica nos Secrets do app: para trocar, rode `python criar_acesso.py` e copie o novo `secrets.toml` para o Streamlit.")
        return
    st.subheader("Trocar senha")
    if formulario_de_senha("Senha atual"):
        st.success("Senha trocada. As outras sessões abertas foram encerradas.")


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
    PAGINA_SUGERIR = st.Page(pagina_sugerir, title="Sugerir divisão", icon=":material/lightbulb:", url_path="sugerir", default=True)
    PAGINA_APOSTAS = st.Page(pagina_apostas, title="Minhas apostas", icon=":material/receipt_long:", url_path="apostas")
    PAGINA_CONFIGURAR = st.Page(pagina_configurar, title="Configurar jogos", icon=":material/tune:", url_path="configurar")
    PAGINA_GERAR = st.Page(pagina_gerar, title="Gerar jogos", icon=":material/casino:", url_path="gerar")
    paginas = [
        PAGINA_SUGERIR,
        PAGINA_CONFIGURAR,
        PAGINA_GERAR,
        PAGINA_APOSTAS,
        st.Page(pagina_sorteios, title="Sorteios", icon=":material/table_rows:", url_path="sorteios"),
        st.Page(pagina_teste, title="Testar o método", icon=":material/science:", url_path="teste"),
        st.Page(pagina_conta, title="Minha conta", icon=":material/person:", url_path="conta"),
    ]
    if st.session_state["conta"]["admin"]:
        paginas.append(st.Page(pagina_usuarios, title="Usuários", icon=":material/group:", url_path="usuarios"))
    pagina = st.navigation(paginas)
    with st.sidebar:
        st.caption(f"Conectado como {st.session_state['conta']['usuario']}")
        if st.button("Sair", icon=":material/logout:", width="stretch"):
            sair()
    pagina.run()
