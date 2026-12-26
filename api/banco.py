"""Banco de dados: SQLite no computador, Postgres na nuvem (basta definir DATABASE_URL).

Para conferir a conexão:  python -m api.banco
"""

import threading
from collections.abc import Iterator
from datetime import datetime, timezone

from sqlalchemy import JSON, Boolean, DateTime, Float, ForeignKey, Integer, String, Text, create_engine, delete, func, insert, inspect, select, text, update
from sqlalchemy.engine import URL, make_url
from sqlalchemy.exc import ArgumentError, SQLAlchemyError
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column

from nucleo.sorteios import COLUNAS, Base, ler_csv, montar_base

from .ajustes import RAIZ, AjusteAusente, ajuste

CSV = RAIZ / "dados" / "sorteios.csv"


def _agora() -> datetime:
    return datetime.now(timezone.utc)


class Tabela(DeclarativeBase):
    pass


class Usuario(Tabela):
    __tablename__ = "usuarios"
    id: Mapped[int] = mapped_column(primary_key=True)
    usuario: Mapped[str] = mapped_column(String(60), unique=True)
    # vazio só no administrador principal: a senha dele fica nos Secrets, para ninguém perder o acesso ao app
    senha_hash: Mapped[str | None] = mapped_column(String(200))
    principal: Mapped[bool] = mapped_column(Boolean, default=False)
    admin: Mapped[bool] = mapped_column(Boolean, default=False)
    ativo: Mapped[bool] = mapped_column(Boolean, default=True)
    trocar_senha: Mapped[bool] = mapped_column(Boolean, default=False)
    criado_em: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_agora)


class Aposta(Tabela):
    __tablename__ = "apostas"
    id: Mapped[int] = mapped_column(primary_key=True)
    usuario_id: Mapped[int | None] = mapped_column(ForeignKey("usuarios.id"))
    nome: Mapped[str] = mapped_column(String(80))
    observacao: Mapped[str] = mapped_column(Text, default="")
    registrada: Mapped[bool] = mapped_column(Boolean, default=False)
    config: Mapped[dict] = mapped_column(JSON)
    jogos: Mapped[list] = mapped_column(JSON)
    resumo: Mapped[dict] = mapped_column(JSON)
    criado_em: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_agora)
    atualizado_em: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_agora, onupdate=_agora)


class Preferencia(Tabela):
    """Configuração salva na tela Configurar. O id é o do usuário: uma linha para cada um."""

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
    ganhadores6: Mapped[int] = mapped_column(Integer, server_default="0")
    rateio6: Mapped[float] = mapped_column(Float, server_default="0")
    acumulado6: Mapped[float] = mapped_column(Float, server_default="0")
    estimativa: Mapped[float] = mapped_column(Float, server_default="0")


class ModeloTreinado(Tabela):
    """Versões do modelo treinadas pelo app. Sem nenhuma ativa, vale a original, em dados/modelo.json."""

    __tablename__ = "modelos"
    id: Mapped[int] = mapped_column(primary_key=True)
    ativo: Mapped[bool] = mapped_column(Boolean, default=False)
    dados: Mapped[dict] = mapped_column(JSON)
    criado_em: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_agora)


class Opcao(Tabela):
    """Opções do app que o administrador muda pela tela."""

    __tablename__ = "opcoes"
    chave: Mapped[str] = mapped_column(String(40), primary_key=True)
    valor: Mapped[str] = mapped_column(Text)


_trava = threading.Lock()
_motor = None
_base: Base | None = None


def usa_sqlite() -> bool:
    return not ajuste("DATABASE_URL", "")


def _endereco() -> URL:
    url = ajuste("DATABASE_URL", "").strip()
    if not url:
        return make_url(f"sqlite:///{(RAIZ / 'dados' / 'gerador.db').as_posix()}")
    for prefixo in ("postgres://", "postgresql://"):
        if url.startswith(prefixo):
            url = "postgresql+psycopg://" + url[len(prefixo):]
    try:
        return make_url(url)
    except (ArgumentError, ValueError):
        raise AjusteAusente("A DATABASE_URL está em formato inválido. Se a senha do banco tiver @, #, / ou %, troque por uma só com letras e números.") from None


def _abrir():
    url = _endereco()
    if not url.drivername.startswith("postgresql"):
        return create_engine(url)
    opcoes = {"connect_timeout": 10, "prepare_threshold": None}  # sem prepared statements: os poolers não aceitam
    if (url.host or "").endswith((".supabase.co", ".supabase.com")) and "sslmode" not in url.query:
        opcoes["sslmode"] = "require"
    return create_engine(url, pool_pre_ping=True, pool_size=3, max_overflow=2, connect_args=opcoes)


def explicar(erro: Exception) -> str:
    """Traduz a falha de conexão para o que precisa ser feito, sem expor a senha."""
    t = str(erro).lower()
    try:
        host = _endereco().host or ""
    except AjusteAusente as e:
        return str(e)
    if "password authentication failed" in t:
        return "O banco recusou a senha. Confira a senha na DATABASE_URL."
    if "tenant" in t and "not found" in t:
        return "O Supabase não reconheceu o projeto. No pooler, o usuário é postgres.<código do projeto>; copie o endereço inteiro em Connect > Session pooler."
    if host.startswith("db.") and host.endswith(".supabase.co"):
        return ("Não consegui conectar ao Supabase. A DATABASE_URL usa a conexão direta (db.….supabase.co), que só funciona em redes com IPv6. "
                "No painel do Supabase, abra Connect > Session pooler e use aquele endereço.")
    return "Não consegui usar o banco de dados. Confira a DATABASE_URL e se o banco está ativo."


def _proteger(s: Session) -> None:
    """Fecha as tabelas para a API pública do Supabase; este app entra como dono e não é afetado."""
    abertas = s.scalars(text("select relname from pg_class where relnamespace = current_schema()::regnamespace and relkind = 'r' and not relrowsecurity")).all()
    for nome in Tabela.metadata.tables:
        if nome in abertas:
            s.execute(text(f'alter table "{nome}" enable row level security'))


def ultimo_concurso(s: Session) -> int:
    return s.scalar(select(func.max(Sorteio.concurso))) or 0


def gravar_sorteios(s: Session, linhas: list[dict]) -> None:
    s.execute(delete(Sorteio))
    s.execute(insert(Sorteio), linhas)


def _migrar(s: Session) -> None:
    """Traz bancos da versão de login único: cria o administrador principal e dá a ele o que já existia."""
    if "usuario_id" not in {c["name"] for c in inspect(s.connection()).get_columns("apostas")}:
        s.execute(text("alter table apostas add column usuario_id integer references usuarios(id)"))
    nome = ajuste("USUARIO").strip().lower()
    principal = s.scalar(select(Usuario).where(Usuario.principal))
    if (principal is None or principal.usuario != nome) and s.scalar(select(Usuario).where(Usuario.usuario == nome)):
        raise AjusteAusente(f"O USUARIO dos Secrets ({nome}) já é de outra pessoa cadastrada. Escolha outro nome para o administrador principal.")
    if principal is None:
        principal = Usuario(usuario=nome, principal=True, admin=True, ativo=True, trocar_senha=False)
        s.add(principal)
        s.flush()
        s.execute(update(Preferencia).where(Preferencia.id == 1).values(id=principal.id))
    principal.usuario = nome
    s.execute(update(Aposta).where(Aposta.usuario_id.is_(None)).values(usuario_id=principal.id, atualizado_em=Aposta.atualizado_em))


def _completar_sorteios(s: Session, linhas: list[dict]) -> None:
    """Bancos antigos não têm as colunas da sena, que o modelo usa: cria e preenche com os sorteios do projeto."""
    existentes = {c["name"] for c in inspect(s.connection()).get_columns("sorteios")}
    novas = {"ganhadores6": "integer", "rateio6": "double precision", "acumulado6": "double precision", "estimativa": "double precision"}
    if faltam := [c for c in novas if c not in existentes]:
        for c in faltam:
            s.execute(text(f"alter table sorteios add column {c} {novas[c]} not null default 0"))
        if ultimo := ultimo_concurso(s):
            s.execute(update(Sorteio), [{c: x[c] for c in ("concurso", *novas)} for x in linhas[:ultimo]])


def motor():
    """Abre o banco no primeiro uso, cria as tabelas e carrega os sorteios do projeto."""
    global _motor
    with _trava:
        if _motor is None:
            m = _abrir()
            linhas = ler_csv(CSV)
            with Session(m) as s, s.begin():  # tudo ou nada: se algo falhar, o banco fica como estava
                Tabela.metadata.create_all(s.connection())
                if m.dialect.name == "postgresql":
                    _proteger(s)
                _migrar(s)
                _completar_sorteios(s, linhas)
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


if __name__ == "__main__":
    print("Banco:", "SQLite local (sem DATABASE_URL)" if usa_sqlite() else "Postgres")
    try:
        with Session(motor()) as s:
            print(f"Conexão certa. Sorteios até o concurso {ultimo_concurso(s)}; usuários: {s.scalar(select(func.count(Usuario.id)))}; apostas salvas: {s.scalar(select(func.count(Aposta.id)))}.")
    except (SQLAlchemyError, AjusteAusente) as e:
        raise SystemExit(f"Falhou: {explicar(e) if isinstance(e, SQLAlchemyError) else e}")
