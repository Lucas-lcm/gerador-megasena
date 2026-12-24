import io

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
    assert len(rotas) == 13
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
    f.append(["Concurso", "Data do Sorteio", *[f"Bola{i}" for i in range(1, 7)], "Ganhadores 4 acertos", "Rateio 4 acertos", "Ganhadores 5 acertos", "Rateio 5 acertos", "Arrecadação Total"])
    for x in linhas:
        f.append([x["concurso"], x["data"], *[x[f"b{i}"] for i in range(1, 7)], x["ganhadores4"], f"R${x['rateio4']:.2f}".replace(".", ","), x["ganhadores5"], x["rateio5"], x["arrecadacao"]])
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
    desligados = dict(usar_popularidade=False, bloquear_senas_e_quinas=False, bloquear_pa_pg=False, usar_seguidos=False, usar_ate_31=False, usar_soma=False, usar_pares=False, usar_linhas_colunas=False)
    assert taxa(**desligados) == 1
    assert 0 < taxa() < taxa(usar_popularidade=False) < 1
    for nome in ("usar_seguidos", "usar_ate_31", "usar_soma", "usar_pares", "usar_linhas_colunas", "bloquear_senas_e_quinas"):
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
