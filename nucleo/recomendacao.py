"""Sugere como dividir um orçamento entre jogos de 6 a 10 dezenas."""

from dataclasses import dataclass
from itertools import combinations
from math import comb, exp

import numpy as np

from . import ErroGerador
from .config import LIMITES, PRECOS, Config
from .gerador import Regras, iguais, previa, sortear
from .sorteios import Base, correcao_da_virada, mascaras

TOTAL = comb(60, 6)
SENA = 1e12  # só precisa ser maior que qualquer orçamento
PARTE_DA_FREQUENCIA = 0.6  # o equilíbrio aceita perder até 40% da chance de prêmio
CONCURSOS_RECENTES = 30


@dataclass(frozen=True)
class Premios:
    quadra: float
    quina: float
    origem: str


def premios_estimados(base: Base, concurso: str) -> Premios:
    """Virada: valores da última edição, corrigidos se a regra mudou. Comum: mediana dos concursos recentes, pela divisão de prêmios atual."""
    if concurso == "virada":
        i = int(np.flatnonzero(base.virada)[-1])
        fator = correcao_da_virada(base)
        return Premios(float(base.rateio4[i] * fator), float(base.rateio5[i] * fator), f"última Mega da Virada (concurso {i + 1})" + ("" if fator == 1 else ", corrigida pela divisão de prêmios atual"))
    def mediana(ganhadores: np.ndarray, rateio: np.ndarray) -> float:
        i = np.flatnonzero(~base.especial & (base.arrecadacao > 0) & (ganhadores > 0))[-CONCURSOS_RECENTES:]
        # a parte da arrecadação que vai para cada faixa muda de tempos em tempos: traz todos para a que vale hoje
        parte = ganhadores[i] * rateio[i] / base.arrecadacao[i]
        return float(np.median(rateio[i] * parte[-1] / parte))

    return Premios(mediana(base.ganhadores4, base.rateio4), mediana(base.ganhadores5, base.rateio5), f"mediana dos últimos {CONCURSOS_RECENTES} concursos comuns, corrigida pela divisão de prêmios atual")


def valor(k: int, acertos: int, p: Premios) -> float:
    """Quanto recebe um jogo de k dezenas com 4, 5 ou 6 acertos."""
    quadras = comb(acertos, 4) * comb(k - acertos, 2)
    quinas = comb(acertos, 5) * (k - acertos)
    return quadras * p.quadra + quinas * p.quina + (SENA if acertos == 6 else 0)


def chance(k: int, acertos: int) -> float:
    return comb(k, acertos) * comb(60 - k, 6 - acertos) / TOTAL


def custo(lotes: dict[int, int]) -> int:
    return sum(q * PRECOS[k] for k, q in lotes.items())


def estimar(lotes: dict[int, int], p: Premios) -> tuple[float, float]:
    """Conta rápida para ordenar as divisões: (chance de prêmio, chance de recuperar o gasto)."""
    gasto = custo(lotes)
    eventos = [(q * chance(k, a), valor(k, a, p)) for k, q in lotes.items() for a in (4, 5, 6)]
    recupera = sum(c for c, v in eventos if v >= gasto)
    menores = [(c, v) for c, v in eventos if v < gasto]
    # dois jogos premiados juntos; jogos espalhados coincidem menos que o puro acaso (0,6)
    recupera += 0.6 * 0.5 * sum(c1 * c2 for c1, v1 in menores for c2, v2 in menores if v1 + v2 >= gasto)
    return 1 - exp(-sum(c for c, _ in eventos)), recupera


def divisoes(orcamento: int, maximo_jogos: int, tamanhos: list[int]) -> list[dict[int, int]]:
    """Todas as divisões com até dois tamanhos que usam praticamente todo o orçamento possível."""
    vistas = {}
    for a, b in list(combinations(sorted(tamanhos), 2)) or [(tamanhos[0], tamanhos[0])]:
        for qb in range(0, min(LIMITES[b], maximo_jogos, orcamento // PRECOS[b]) + 1):
            qa = min(LIMITES[a], maximo_jogos - qb, (orcamento - qb * PRECOS[b]) // PRECOS[a]) if a != b else 0
            lotes = {k: q for k, q in ((a, qa), (b, qb)) if q}
            if lotes:
                vistas[tuple(sorted(lotes.items()))] = lotes
    if not vistas:
        return []
    maior = max(custo(x) for x in vistas.values())
    return [x for x in vistas.values() if custo(x) >= 0.97 * maior]


def escolher(opcoes: list[dict[int, int]], p: Premios) -> dict[str, dict[int, int]]:
    notas = [(x, *estimar(x, p)) for x in opcoes]
    frequencia = max(notas, key=lambda n: (n[1], n[2]))
    recuperar = max(notas, key=lambda n: (n[2], n[1]))
    equilibrio = max((n for n in notas if n[1] >= PARTE_DA_FREQUENCIA * frequencia[1]), key=lambda n: (n[2], n[1]))
    return {"equilibrio": equilibrio[0], "frequencia": frequencia[0], "recuperar": recuperar[0]}


def _amostra_de_jogos(regras: Regras, lotes: dict[int, int], reservas: dict[int, np.ndarray]) -> list[tuple[int, np.ndarray]]:
    """Jogos bem espalhados, montados rápido, só para medir as chances."""
    escolhidos = []
    for k, q in sorted(lotes.items(), reverse=True):
        if k not in reservas:
            reservas[k] = mascaras(regras.aceitos(k, 1500))
        reserva = reservas[k]
        peso = lambda m: np.where((n := iguais(reserva, m).astype(float)) >= 2, 6.0 ** (n - 2), 0).sum(axis=1)
        repeticao = sum((peso(m) for _, m in escolhidos), np.zeros(len(reserva)))
        meus = []
        for _ in range(q):
            i = int(np.argmin(repeticao))
            meus.append(reserva[i])
            repeticao += peso(reserva[i:i + 1])
            repeticao[i] = np.inf
        escolhidos.append((k, np.array(meus)))
    return escolhidos


def medir(jogos: list[tuple[int, np.ndarray]], gasto: int, p: Premios, rng: np.random.Generator) -> tuple[float, float]:
    """Chance de algum prêmio e de recuperar o gasto, por simulação."""
    m = np.concatenate([x for _, x in jogos])
    tabela = np.zeros((11, 7))
    for k in PRECOS:
        tabela[k, 4:] = [valor(k, a, p) for a in (4, 5, 6)]
    tamanho = np.concatenate([np.full(len(x), k) for k, x in jogos])
    alvo = int(np.clip(150_000_000 // len(m), 300_000, 1_500_000))
    lote = max(2_000, min(40_000, 4_000_000 // len(m)))
    total = premiados = pagos = 0
    while total < alvo:
        s = mascaras(sortear(rng, 6, lote))
        acertos = iguais(s, m)
        i, j = np.nonzero(acertos >= 4)
        ganho = np.bincount(i, weights=tabela[tamanho[j], acertos[i, j]], minlength=len(s))
        total += len(s)
        premiados += int((ganho > 0).sum())
        pagos += int((ganho >= gasto).sum())
    return premiados / total, pagos / total


def recomendar(orcamento: int, concurso: str, maximo_jogos: int, config: Config, base: Base) -> dict:
    p = premios_estimados(base, concurso)
    filtros = config.model_copy(update={f"jogos_de_{k}": 1 for k in PRECOS})
    passam = [k for k, t in previa(filtros, base).items() if t > 0.0002]
    if not passam:
        raise ErroGerador("Com os filtros salvos, quase nenhum jogo passa. Afrouxe algum em Configurar jogos.")
    escolhas = escolher(divisoes(orcamento, maximo_jogos, passam) or [{}], p)
    if not escolhas["equilibrio"]:
        raise ErroGerador(f"O orçamento não cobre nenhum jogo. O menor custa R$ {PRECOS[min(passam)]}.")

    rng = np.random.default_rng(1)  # fixo: o mesmo pedido mostra sempre os mesmos números
    regras, reservas, opcoes = Regras(filtros, base, rng), {}, []
    for objetivo, lotes in escolhas.items():
        igual = next((o for o in opcoes if o["lotes"] == lotes), None)
        if igual:
            igual["objetivos"].append(objetivo)
            continue
        gasto = custo(lotes)
        premio, recupera = medir(_amostra_de_jogos(regras, lotes, reservas), gasto, p, rng)
        simples = gasto / PRECOS[6]
        opcoes.append({
            "objetivos": [objetivo], "lotes": lotes, "quantidade": sum(lotes.values()), "custo": gasto,
            "chance_premio": premio, "chance_recuperar": recupera, "sena_1_em": round(TOTAL / simples),
            "retorno_medio": simples * (chance(6, 4) * p.quadra + chance(6, 5) * p.quina),
            "quadra_minima": _quadra_minima(lotes, gasto, p),
        })
    return {"concurso": concurso, "orcamento": orcamento, "premio_quadra": p.quadra, "premio_quina": p.quina, "origem_dos_premios": p.origem,
            "tamanhos_sem_jogos": [k for k in PRECOS if k not in passam], "opcoes": opcoes}


def _quadra_minima(lotes: dict[int, int], gasto: int, p: Premios) -> float | None:
    """Valor da quadra abaixo do qual 4 acertos num jogo da divisão deixam de cobrir o gasto."""
    maior = max(lotes)
    minima = gasto / comb(maior - 4, 2)
    return round(minima, 2) if minima <= p.quadra else None
