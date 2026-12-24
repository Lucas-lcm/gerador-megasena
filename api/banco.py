"""Banco de dados: SQLite no computador, Postgres na nuvem (basta definir DATABASE_URL)."""

import threading
from collections.abc import Iterator
from datetime import datetime, timezone

from sqlalchemy import JSON, Boolean, DateTime, Float, Integer, String, Text, create_engine, delete, func, insert, select
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column

from nucleo.sorteios import COLUNAS, Base, ler_csv, montar_base

from .ajustes import RAIZ, ajuste

CSV = RAIZ / "dados" / "sorteios.csv"


def _agora() -> datetime:
    return datetime.now(timezone.utc)


class Tabela(DeclarativeBase):
    pass


class Aposta(Tabela):
    __tablename__ = "apostas"
    id: Mapped[int] = mapped_column(primary_key=True)
    nome: Mapped[str] = mapped_column(String(80))
    observacao: Mapped[str] = mapped_column(Text, default="")
    registrada: Mapped[bool] = mapped_column(Boolean, default=False)
    config: Mapped[dict] = mapped_column(JSON)
    jogos: Mapped[list] = mapped_column(JSON)
    resumo: Mapped[dict] = mapped_column(JSON)
    criado_em: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_agora)
    atualizado_em: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_agora, onupdate=_agora)


class Preferencia(Tabela):
    """Configuração salva na tela Configurar (uma linha só, pois o acesso é único)."""

    __tablename__ = "preferencias"
    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=False)
    config: Mapped[dict] = mapped_column(JSON)
    atualizado_em: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_agora, onupdate=_agora)


class Sorteio(Tabela):
    __tablename__ = "sorteios"
    concurso: Mapped[int] = mapped_column(primary_key=True, autoincrement=False)
    data: Mapped[str] = mapped_column(String(10))
    b1: Mapped[int]
    b2: Mapped[int]
    b3: Mapped[int]
    b4: Mapped[int]
    b5: Mapped[int]
    b6: Mapped[int]
    ganhadores4: Mapped[int] = mapped_column(Integer)
    rateio4: Mapped[float] = mapped_column(Float)
    ganhadores5: Mapped[int] = mapped_column(Integer)
    rateio5: Mapped[float] = mapped_column(Float)
    arrecadacao: Mapped[float] = mapped_column(Float)


_trava = threading.Lock()
_motor = None
_base: Base | None = None


def usa_sqlite() -> bool:
    return not ajuste("DATABASE_URL", "")


def _endereco() -> str:
    url = ajuste("DATABASE_URL", "")
    if not url:
        return f"sqlite:///{(RAIZ / 'dados' / 'gerador.db').as_posix()}"
    for prefixo in ("postgres://", "postgresql://"):
        if url.startswith(prefixo):
            return "postgresql+psycopg://" + url[len(prefixo):]
    return url


def ultimo_concurso(s: Session) -> int:
    return s.scalar(select(func.max(Sorteio.concurso))) or 0


def gravar_sorteios(s: Session, linhas: list[dict]) -> None:
    s.execute(delete(Sorteio))
    s.execute(insert(Sorteio), linhas)


def motor():
    """Abre o banco no primeiro uso, cria as tabelas e carrega os sorteios do projeto."""
    global _motor
    with _trava:
        if _motor is None:
            m = create_engine(_endereco(), pool_pre_ping=True)
            Tabela.metadata.create_all(m)
            linhas = ler_csv(CSV)
            with Session(m) as s, s.begin():
                if ultimo_concurso(s) < linhas[-1]["concurso"]:
                    gravar_sorteios(s, linhas)
            _motor = m
    return _motor


def sessao() -> Iterator[Session]:
    with Session(motor(), expire_on_commit=False) as s:
        yield s


def base_atual(s: Session) -> Base:
    """Sorteios prontos para cálculo; só relê o banco quando chega concurso novo."""
    global _base
    atual = _base
    if atual is None or atual.ultimo_concurso != ultimo_concurso(s):
        linhas = s.scalars(select(Sorteio).order_by(Sorteio.concurso)).all()
        atual = _base = montar_base([{c: getattr(x, c) for c in COLUNAS} for x in linhas])
    return atual


def esquecer_base() -> None:
    global _base
    _base = None
