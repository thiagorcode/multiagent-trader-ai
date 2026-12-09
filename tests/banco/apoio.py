"""Tipos de apoio dos testes de banco."""

from dataclasses import dataclass

from alembic.config import Config
from sqlalchemy import Engine, create_engine


@dataclass(frozen=True)
class BancoTeste:
    url_admin: str
    url_app: str
    url_leitura: str
    alembic: Config

    def engine(self, papel: str) -> Engine:
        url = {"admin": self.url_admin, "app": self.url_app, "leitura": self.url_leitura}[papel]
        return create_engine(url)
