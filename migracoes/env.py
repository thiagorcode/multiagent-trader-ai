"""Configuração do Alembic: de onde vem a URL e quais modelos comparar no autogenerate."""

from logging.config import fileConfig

from alembic import context
from sqlalchemy import Connection, create_engine, pool

from trader_ai.banco.conexao import url_do_ambiente
from trader_ai.banco.modelos import Base

config = context.config
if config.config_file_name is not None and config.attributes.get("configurar_log", True):
    fileConfig(config.config_file_name)

# Metadados dos modelos: base do `alembic revision --autogenerate` e do `alembic check`.
target_metadata = Base.metadata


def _url() -> str:
    # Testes passam a URL do banco temporário; no uso normal vem do ambiente (dono do esquema).
    url: str | None = config.attributes.get("url")
    return url or url_do_ambiente("DATABASE_URL_ADMIN")


def _executar(conexao: Connection) -> None:
    context.configure(connection=conexao, target_metadata=target_metadata, compare_type=True)
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_offline() -> None:
    """Gera o SQL sem conectar (`alembic upgrade head --sql`), para revisar antes de aplicar."""
    context.configure(url=_url(), target_metadata=target_metadata, literal_binds=True)
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    # NullPool: abre uma conexão, migra e fecha. Pool só faz sentido em processo longo.
    engine = create_engine(_url(), poolclass=pool.NullPool)
    with engine.connect() as conexao:
        _executar(conexao)


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
