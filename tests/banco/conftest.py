"""Fixtures de banco: cada teste ganha um banco temporário, migrado do zero, e apagado no fim.

Precisam de um Postgres (docker compose up) e das variáveis do .env:
    uv run --env-file .env pytest
Sem as variáveis, os testes de banco são PULADOS, a não ser que EXIGIR_BANCO=1 (no CI),
quando a falta do banco vira falha: assim o CI nunca passa "sem testar o banco".
"""

import os
import uuid
from collections.abc import Iterator
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, make_url, text

from tests.banco.apoio import BancoTeste

RAIZ = Path(__file__).parents[2]


def _variaveis() -> tuple[str, str, str]:
    nomes = ("DATABASE_URL_ADMIN", "DATABASE_URL", "DATABASE_URL_LEITURA")
    valores = [os.environ.get(n) for n in nomes]
    faltando = [n for n, v in zip(nomes, valores, strict=True) if not v]
    if faltando:
        motivo = f"sem {', '.join(faltando)} (rode com `uv run --env-file .env pytest`)"
        if os.environ.get("EXIGIR_BANCO") == "1":
            pytest.fail(motivo)
        pytest.skip(motivo)
    admin, app, leitura = (v for v in valores if v)
    return admin, app, leitura


@pytest.fixture
def banco() -> Iterator[BancoTeste]:
    admin, app, leitura = _variaveis()
    nome = f"trader_teste_{uuid.uuid4().hex[:12]}"

    # CREATE/DROP DATABASE não rodam dentro de transação: AUTOCOMMIT.
    servidor = create_engine(admin, isolation_level="AUTOCOMMIT")
    with servidor.connect() as c:
        c.execute(text(f'CREATE DATABASE "{nome}"'))

    def no_banco(url: str) -> str:
        return make_url(url).set(database=nome).render_as_string(hide_password=False)

    cfg = Config(str(RAIZ / "alembic.ini"))
    cfg.attributes["url"] = no_banco(admin)
    cfg.attributes["configurar_log"] = False
    command.upgrade(cfg, "head")
    try:
        yield BancoTeste(no_banco(admin), no_banco(app), no_banco(leitura), cfg)
    finally:
        with servidor.connect() as c:
            c.execute(text(f'DROP DATABASE IF EXISTS "{nome}" WITH (FORCE)'))
        servidor.dispose()
