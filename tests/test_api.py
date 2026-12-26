import io
import sqlite3
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from openpyxl import Workbook

from api import banco, seguranca
from api.banco import CSV
from api.main import api
from nucleo.sorteios import ler_csv


@pytest.fixture()
def http():
    seguranca._falhas.clear()
    return TestClient(api)


@pytest.fixture()
def logado(http):
    r = http.post("/auth/token", data={"username": "teste", "password": "senha-de-teste"})
    http.headers["Authorization"] = "Bearer " + r.json()["access_token"]
    return http


def test_tudo_exige_login(http):
    abertas = {"/saude", "/auth/token"}
    rotas = [(m, p) for p, ms in http.get("/openapi.json").json()["paths"].items() for m in ms if p not in abertas]
    assert len(rotas) == 27
    for metodo, caminho in rotas:
        assert http.request(metodo, caminho.replace("{id}", "1")).status_code == 401, (metodo, caminho)
        assert http.request(metodo, caminho.replace("{id}", "1"), headers={"Authorization": "Bearer falso"}).status_code == 401


def test_senha_errada_e_bloqueio(http):
    for _ in range(5):
        assert http.post("/auth/token", data={"username": "teste", "password": "errada"}).status_code == 401
    assert http.post("/auth/token", data={"username": "teste", "password": "senha-de-teste"}).status_code == 429


def test_trocar_a_senha_derruba_a_sessao(logado, monkeypatch):
    assert logado.get("/apostas").status_code == 200
    monkeypatch.setenv("SENHA_HASH", seguranca.criar_hash("outra-senha-qualquer"))
    assert logado.get("/apostas").status_code == 401


def test_crud(logado):
    r = logado.post("/apostas", json={"nome": "Virada", "config": {"jogos_de_7": 3}})
    assert r.status_code == 201 and len(r.json()["jogos"]) == 3 and r.json()["resumo"]["custo"] == 126
    id = r.json()["id"]
    assert logado.get("/apostas").json()[0]["id"] == id
    r = logado.patch(f"/apostas/{id}", json={"nome": "Virada 2026", "registrada": True})
    assert r.json()["nome"] == "Virada 2026" and r.json()["registrada"] is True
    assert logado.get(f"/apostas/{id}").json()["registrada"] is True
    assert logado.patch(f"/apostas/{id}", json={"jogos": [[1, 2, 3, 4, 5, 6]]}).status_code == 422
    assert logado.patch(f"/apostas/{id}", json={"nome": "   "}).status_code == 422
    assert logado.delete(f"/apostas/{id}").status_code == 204
    assert logado.get(f"/apostas/{id}").status_code == 404


def test_pedidos_invalidos(logado):
    for config, trecho in [({"jogos_de_7": 40}, "orçamento"), ({"jogos_de_7": 0}, "pelo menos um"), ({"soma_minima": 200, "soma_maxima": 100}, "soma"), ({"inventado": 1}, "Extra")]:
        r = logado.post("/apostas", json={"config": config})
        assert r.status_code == 422 and trecho in r.text
    r = logado.post("/apostas", json={"config": {"soma_maxima": 120}})
    assert r.status_code == 422 and "soma" in r.json()["detail"]


def _planilha(linhas) -> bytes:
    livro = Workbook()
    f = livro.active
    f.append(["Concurso", "Data do Sorteio", *[f"Bola{i}" for i in range(1, 7)], "Ganhadores 4 acertos", "Rateio 4 acertos", "Ganhadores 5 acertos", "Rateio 5 acertos", "Arrecadação Total",
              "Ganhadores 6 acertos", "Rateio 6 acertos", "Acumulado 6 acertos", "Estimativa prêmio"])
    for x in linhas:
        f.append([x["concurso"], x["data"], *[x[f"b{i}"] for i in range(1, 7)], x["ganhadores4"], f"R${x['rateio4']:.2f}".replace(".", ","), x["ganhadores5"], x["rateio5"], x["arrecadacao"], x["ganhadores6"], x["rateio6"], x["acumulado6"], x["estimativa"]])
    b = io.BytesIO()
    livro.save(b)
    return b.getvalue()


def test_atualizar_sorteios(logado):
    linhas = ler_csv(CSV)
    n = len(linhas)
    envia = lambda b: logado.put("/sorteios", files={"planilha": ("Mega-Sena.xlsx", b)})
    assert envia(b"nao e planilha").status_code == 422
    assert "concurso 100" in envia(_planilha(linhas[:99] + linhas[100:])).json()["detail"]
    assert envia(_planilha(linhas[:-1])).status_code == 422  # mais antiga que a atual
    assert logado.get("/sorteios").json()["total"] == n
    novo = {**linhas[-1], "concurso": n + 1, "data": "19/12/2026", "b1": 1, "b2": 2, "b3": 3, "b4": 4, "b5": 5, "b6": 7}
    assert envia(_planilha(linhas + [novo])).json()["total"] == n + 1
    r = logado.post("/apostas", json={"config": {"jogos_de_7": 1}})
    assert r.json()["resumo"]["ultimo_concurso"] == n + 1


def test_opiniao_do_modelo(logado, pessoa):
    a = logado.post("/apostas", json={"config": {"jogos_de_6": 3, "jogos_de_7": 2, "jogos_de_9": 1}}).json()
    r = logado.get(f"/apostas/{a['id']}/opiniao").json()
    assert r["concurso"] == "comum" and len(r["jogos"]) == 6
    assert all(0 <= o["menos_gente_quadra"] <= 1 and 0 <= o["melhor_que"] <= 1 for o in r["jogos"])
    media = lambda c: sum(o[c] for o in r["jogos"]) / 6
    assert media("melhor_que") > 0.6 and media("premio_quadra") > r["ao_acaso"]["premio_quadra"]  # o gerador já busca jogos pouco apostados
    assert logado.get(f"/apostas/{a['id']}/opiniao").json() == r  # a mesma pergunta tem sempre a mesma resposta
    v = logado.get(f"/apostas/{a['id']}/opiniao", params={"concurso": "virada"}).json()
    assert v["ao_acaso"]["premio_quadra"] < r["ao_acaso"]["premio_quadra"]
    assert logado.get(f"/apostas/{a['id']}/opiniao", params={"concurso": "quina"}).status_code == 422
    assert pessoa.get(f"/apostas/{a['id']}/opiniao").status_code == 404


def test_conferir_jogo(logado):
    confere = lambda d, **p: logado.post("/jogos/conferencia", json={"dezenas": d, **p})
    r = confere([57, 51, 43, 33, 30, 28]).json()  # o resultado do concurso 3099
    ganho = next(p for p in r["premiados"] if p["concurso"] == 3099)
    x = ler_csv(CSV)[3098]
    assert r["faixas"][0]["vezes"] == 1 and ganho["acertos"] == 6 and ganho["premio"] == pytest.approx(x["rateio6"] / 2)  # dividiria com quem ganhou
    assert "bloquear_senas_e_quinas" in r["reprovado_em"] and r["preco"] == 6
    datas = confere([5, 7, 10, 12, 13, 17]).json()
    assert datas["opiniao"]["melhor_que"] < 0.05 and "usar_ate_31" in datas["reprovado_em"] and datas["faixas"][2]["esperado"] == pytest.approx(1.33, abs=0.02)
    grande = confere(list(range(1, 61, 3)), concurso="virada").json()
    assert len(grande["dezenas"]) == 20 and grande["preco"] == 38760 * 6
    for errado, trecho in (([1, 2, 3, 4, 5], "6 a 20"), ([1, 2, 3, 4, 5, 5], "repetida"), ([1, 2, 3, 4, 5, 61], "01 a 60")):
        e = confere(errado)
        assert e.status_code == 422 and trecho in e.text


def test_link_do_documento(logado, pessoa):
    assert pessoa.get("/modelo").json()["documento"] == ""
    link = {"endereco": "https://github.com/alguem/repo/blob/main/doc.pdf"}
    assert pessoa.put("/modelo/documento", json=link).status_code == 403
    assert logado.put("/modelo/documento", json={"endereco": "javascript:alert(1)"}).status_code == 422
    assert logado.put("/modelo/documento", json=link).status_code == 200 and pessoa.get("/modelo").json()["documento"] == link["endereco"]
    logado.put("/modelo/documento", json={"endereco": ""})
    assert pessoa.get("/modelo").json()["documento"] == ""


def test_versoes_do_modelo(logado, pessoa):
    r = pessoa.get("/modelo").json()
    assert r["id"] == 0 and r["ultimo_concurso"] == 3099 and r["estudo"]["algoritmos"][0]["algoritmo"] == "Regressão logística"
    assert pessoa.get("/modelo/versoes").status_code == pessoa.post("/modelo/versoes").status_code == pessoa.put("/modelo/versoes/0").status_code == 403
    base = logado.get("/sorteios").json()["total"]
    if base == 3099:
        assert logado.post("/modelo/versoes").status_code == 409  # nada de novo para aprender
        linhas = ler_csv(CSV)
        logado.put("/sorteios", files={"planilha": ("x.xlsx", _planilha([*linhas, {**linhas[-1], "concurso": 3100, "data": "31/12/2026"}]))})
    v = logado.post("/modelo/versoes").json()
    assert v["ativo"] is False and v["ultimo_concurso"] == 3100 and v["avaliacao"]["no_teste"]["quadra"]["auc"] > 0.88
    assert logado.get("/modelo").json()["id"] == 0  # treinar não troca a versão em uso
    assert logado.put(f"/modelo/versoes/{v['id']}").json()["ativo"] is True and pessoa.get("/modelo").json()["id"] == v["id"]
    assert [x["ativo"] for x in logado.get("/modelo/versoes").json()] == [True, False]
    assert logado.put("/modelo/versoes/999").status_code == 404
    logado.put("/modelo/versoes/0")
    assert pessoa.get("/modelo").json()["id"] == 0


def test_teste_honesto(logado):
    r = logado.post("/testes", json={}).json()
    assert abs(r["gerador"]["quadras"] / r["quadras_esperadas"] - 1) < 0.1 and r["ganho_premio_quadra"] > 0


def test_configuracao_salva_vale_para_gerar(logado):
    original = logado.get("/configuracao").json()
    assert original["jogos_de_7"] == 28 and original["usar_soma"] is True
    nova = {**original, "jogos_de_7": 0, "jogos_de_6": 5, "jogos_de_9": 1, "usar_soma": False}
    assert logado.put("/configuracao", json=nova).status_code == 200
    assert logado.get("/configuracao").json() == nova
    r = logado.post("/apostas", json={}).json()
    assert sorted(map(len, r["jogos"])) == [6] * 5 + [9] and r["config"] == nova and r["resumo"]["custo"] == 5 * 6 + 504
    assert logado.put("/configuracao", json={**nova, "orcamento_maximo": 100}).status_code == 422
    assert logado.get("/configuracao").json() == nova
    assert logado.delete("/configuracao").json() == original == logado.get("/configuracao").json()


def test_previa(logado):
    taxa = lambda **c: logado.post("/configuracao/previa", json=c).json()["aprovacao"]["7"]
    desligados = dict(usar_popularidade=False, bloquear_senas_e_quinas=False, bloquear_pa_pg=False, usar_seguidos=False, usar_ate_31=False, usar_soma=False, usar_pares=False, usar_linhas_colunas=False, usar_agrupamentos=False)
    assert taxa(**desligados) == 1
    assert 0 < taxa() < taxa(usar_popularidade=False) < 1
    for nome in ("usar_seguidos", "usar_ate_31", "usar_soma", "usar_pares", "usar_linhas_colunas", "usar_agrupamentos", "bloquear_senas_e_quinas"):
        assert taxa(**{**desligados, nome: True}) < 1, nome
    assert taxa(soma_maxima=120) == 0


def test_recomendacao(logado):
    pede = lambda **p: logado.post("/recomendacao", json=p)
    r = pede(orcamento=1200, concurso="virada").json()
    por_objetivo = {x: o for o in r["opcoes"] for x in o["objetivos"]}
    assert set(por_objetivo) == {"equilibrio", "frequencia", "recuperar"}
    for o in r["opcoes"]:
        assert o["custo"] == sum({"6": 6, "7": 42, "8": 168, "9": 504, "10": 1260}[k] * q for k, q in o["lotes"].items()) <= 1200
    e, f, g = (por_objetivo[x] for x in ("equilibrio", "frequencia", "recuperar"))
    assert f["chance_premio"] >= e["chance_premio"] >= g["chance_premio"]
    assert g["chance_recuperar"] >= e["chance_recuperar"] >= f["chance_recuperar"]
    assert f["lotes"] == {"6": 200} and abs(f["chance_premio"] - 0.085) < 0.002  # conferido com os 50 milhões de resultados
    assert all(o["quantidade"] <= 30 for o in pede(orcamento=1200, maximo_jogos=30).json()["opcoes"])
    assert pede(orcamento=300, concurso="comum").json()["opcoes"][0]["lotes"] == {"6": 50}
    assert pede(orcamento=5).status_code == 422 and pede(orcamento=100, concurso="quina").status_code == 422
    # aprovar: gera exatamente a divisão sugerida
    config = {**logado.get("/configuracao").json(), "jogos_de_7": 0, "orcamento_maximo": 1200, **{f"jogos_de_{k}": q for k, q in g["lotes"].items()}}
    a = logado.post("/apostas", json={"config": config}).json()
    assert a["resumo"]["custo"] == g["custo"] and a["resumo"]["quantidade"] == g["quantidade"]


def test_recomendacao_respeita_os_filtros(logado):
    original = logado.get("/configuracao").json()
    logado.put("/configuracao", json={**original, "maximo_por_linha": 1, "jogos_de_7": 0, "jogos_de_6": 1})
    r = logado.post("/recomendacao", json={"orcamento": 1200}).json()
    logado.delete("/configuracao")
    assert r["tamanhos_sem_jogos"] == [7, 8, 9, 10] and r["opcoes"][0]["lotes"] == {"6": 200}


@pytest.mark.parametrize("url, trecho", [
    ("postgresql://postgres:segredo123@db.abcdefghijklmnopqrst.supabase.co:5432/postgres", "Session pooler"),
    ("postgresql://u:segredo123@127.0.0.1:1/x", "banco de dados"),
    ("postgresql://u:segredo123@servidor:porta/x", "formato inválido"),
])
def test_banco_fora_do_ar_explica_o_problema(logado, monkeypatch, url, trecho):
    monkeypatch.setenv("DATABASE_URL", url)
    monkeypatch.setattr(banco, "_motor", None)
    r = logado.get("/configuracao")
    assert r.status_code == 503 and trecho in r.json()["detail"] and "redo123" not in r.text


SENHA = "minha-senha-nova"


def _entrar(usuario, senha):
    h = TestClient(api)
    r = h.post("/auth/token", data={"username": usuario, "password": senha})
    if r.status_code == 200:
        h.headers["Authorization"] = "Bearer " + r.json()["access_token"]
    return r.status_code, h


@pytest.fixture()
def pessoa(logado):
    """Usuário comum que já trocou a senha temporária."""
    r = logado.post("/usuarios", json={"usuario": f"pessoa{uuid4().hex[:8]}"}).json()
    _, h = _entrar(r["usuario"], r["senha_temporaria"])
    t = h.put("/conta/senha", json={"senha_atual": r["senha_temporaria"], "senha_nova": SENHA}).json()
    h.headers["Authorization"] = "Bearer " + t["access_token"]
    h.id, h.nome = r["id"], r["usuario"]
    return h


def test_primeiro_acesso_obriga_a_trocar_a_senha(logado):
    r = logado.post("/usuarios", json={"usuario": " Antonio.G "})
    assert r.status_code == 201 and r.json()["usuario"] == "antonio.g" and "senha_hash" not in r.text
    temporaria = r.json()["senha_temporaria"]
    assert logado.post("/usuarios", json={"usuario": "ANTONIO.G"}).status_code == 409
    assert logado.post("/usuarios", json={"usuario": "com espaço"}).status_code == 422
    codigo, h = _entrar("Antonio.G", temporaria)
    assert codigo == 200 and h.get("/conta").json()["trocar_senha"] is True
    assert h.get("/apostas").status_code == 403 and h.post("/apostas", json={}).status_code == 403
    assert h.put("/conta/senha", json={"senha_atual": "errada", "senha_nova": SENHA}).status_code == 422
    assert h.put("/conta/senha", json={"senha_atual": temporaria, "senha_nova": "curta"}).status_code == 422
    r = h.put("/conta/senha", json={"senha_atual": temporaria, "senha_nova": SENHA})
    assert r.status_code == 200 and h.get("/conta").status_code == 401  # a sessão antiga caiu
    h.headers["Authorization"] = "Bearer " + r.json()["access_token"]
    assert h.get("/apostas").json() == []
    assert _entrar("antonio.g", temporaria)[0] == 401 and _entrar("antonio.g", SENHA)[0] == 200


def test_cada_um_ve_so_o_que_e_seu(logado, pessoa):
    minha = logado.post("/apostas", json={"config": {"jogos_de_7": 1}}).json()["id"]
    dela = pessoa.post("/apostas", json={"config": {"jogos_de_7": 2}}).json()["id"]
    assert [a["id"] for a in pessoa.get("/apostas").json()] == [dela]
    assert dela not in [a["id"] for a in logado.get("/apostas").json()]
    for h, id in ((pessoa, minha), (logado, dela)):  # nem o administrador vê a dos outros
        assert h.get(f"/apostas/{id}").status_code == h.patch(f"/apostas/{id}", json={"nome": "x"}).status_code == h.delete(f"/apostas/{id}").status_code == 404
    padrao = logado.get("/configuracao").json()
    assert pessoa.put("/configuracao", json={**padrao, "jogos_de_7": 3}).status_code == 200
    assert logado.get("/configuracao").json() == padrao and pessoa.get("/configuracao").json()["jogos_de_7"] == 3


def test_so_administrador_gerencia(logado, pessoa):
    assert pessoa.get("/usuarios").status_code == pessoa.post("/usuarios", json={"usuario": "outro"}).status_code == 403
    assert pessoa.patch(f"/usuarios/{pessoa.id}", json={"admin": True}).status_code == 403
    assert pessoa.post(f"/usuarios/{pessoa.id}/senha").status_code == pessoa.delete(f"/usuarios/{pessoa.id}").status_code == 403
    assert pessoa.put("/sorteios", files={"planilha": ("x.xlsx", b"x")}).status_code == 403
    assert pessoa.get("/sorteios").status_code == 200
    assert logado.patch(f"/usuarios/{pessoa.id}", json={"admin": True}).json()["admin"] is True
    assert pessoa.get("/usuarios").status_code == 200  # vale na hora, sem entrar de novo
    principal = next(u for u in pessoa.get("/usuarios").json() if u["principal"])
    for id in (principal["id"], pessoa.id):  # ninguém mexe no principal nem em si mesmo
        assert pessoa.patch(f"/usuarios/{id}", json={"ativo": False}).status_code == pessoa.post(f"/usuarios/{id}/senha").status_code == pessoa.delete(f"/usuarios/{id}").status_code == 409
    assert logado.put("/conta/senha", json={"senha_atual": "senha-de-teste", "senha_nova": SENHA}).status_code == 409


def test_desativar_nova_senha_e_apagar(logado, pessoa):
    logado.patch(f"/usuarios/{pessoa.id}", json={"ativo": False})
    assert pessoa.get("/conta").status_code == 401 and _entrar(pessoa.nome, SENHA)[0] == 401
    logado.patch(f"/usuarios/{pessoa.id}", json={"ativo": True})
    codigo, h = _entrar(pessoa.nome, SENHA)
    assert codigo == 200
    h.post("/apostas", json={"config": {"jogos_de_7": 1}})
    r = logado.post(f"/usuarios/{pessoa.id}/senha").json()
    assert h.get("/conta").status_code == 401 and _entrar(pessoa.nome, SENHA)[0] == 401
    _, h = _entrar(pessoa.nome, r["senha_temporaria"])
    assert h.get("/conta").json()["trocar_senha"] is True
    assert logado.delete(f"/usuarios/{pessoa.id}").status_code == 409  # tem aposta salva
    vazio = logado.post("/usuarios", json={"usuario": f"vazio{uuid4().hex[:8]}"}).json()
    assert logado.delete(f"/usuarios/{vazio['id']}").status_code == 204
    assert _entrar(vazio["usuario"], vazio["senha_temporaria"])[0] == 401


def test_bloqueio_e_por_usuario(logado, pessoa):
    for _ in range(5):
        assert _entrar(pessoa.nome, "errada")[0] == 401
    assert _entrar(pessoa.nome, SENHA)[0] == 429 and _entrar("teste", "senha-de-teste")[0] == 200


def test_migra_banco_do_login_unico(tmp_path, monkeypatch):
    arquivo = tmp_path / "antigo.db"
    with sqlite3.connect(arquivo) as c:
        c.executescript("""
            create table apostas (id integer primary key, nome varchar(80) not null, observacao text not null, registrada boolean not null, config json not null,
                                  jogos json not null, resumo json not null, criado_em datetime not null, atualizado_em datetime not null);
            create table sorteios (concurso integer primary key, data varchar(10) not null, b1 int not null, b2 int not null, b3 int not null, b4 int not null, b5 int not null, b6 int not null,
                                  ganhadores4 int not null, rateio4 float not null, ganhadores5 int not null, rateio5 float not null, arrecadacao float not null);
            create table preferencias (id integer primary key, config json not null, atualizado_em datetime not null);
            insert into apostas values (7, 'antiga', '', 0, '{}', '[[1,2,3,4,5,6]]', '{}', '2026-12-23 10:00:00', '2026-12-23 11:00:00');
            insert into preferencias values (1, '{"jogos_de_7": 9}', '2026-12-23 10:00:00');
        """)
        antigas = ["concurso", "data", "b1", "b2", "b3", "b4", "b5", "b6", "ganhadores4", "rateio4", "ganhadores5", "rateio5", "arrecadacao"]
        c.executemany(f"insert into sorteios values ({', '.join(':' + k for k in antigas)})", ler_csv(CSV))
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{arquivo}")
    for _ in range(2):  # abrir de novo não muda nada
        monkeypatch.setattr(banco, "_motor", None)
        banco.esquecer_base()
        _, h = _entrar("teste", "senha-de-teste")
        a = h.get("/apostas").json()
        assert [x["nome"] for x in a] == ["antiga"] and a[0]["atualizado_em"].startswith("2026-12-23T11:00")
        assert h.get("/configuracao").json()["jogos_de_7"] == 9 and len(h.get("/usuarios").json()) == 1
        assert h.get("/configuracao").json()["usar_agrupamentos"] is True  # filtro novo vale para configurações antigas
        assert h.get("/apostas/7/opiniao").json()["jogos"][0]["menos_gente_quadra"] < 0.5  # as colunas novas foram preenchidas
    banco.esquecer_base()
