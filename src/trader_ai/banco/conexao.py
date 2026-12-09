"""Criação do engine a partir de variáveis de ambiente (regra 7: segredos só no ambiente).

Três URLs, uma por papel do banco:
- DATABASE_URL         -> trader_app: o pipeline (INSERT; UPDATE só em tabelas de coleta)
- DATABASE_URL_LEITURA -> trader_leitura: o dashboard (só SELECT)
- DATABASE_URL_ADMIN   -> dono do esquema: só as migrações
"""

import os

from sqlalchemy import Engine, create_engine


class ErroConexao(Exception):
    """Variável de ambiente do banco ausente."""


def url_do_ambiente(variavel: str = "DATABASE_URL") -> str:
    url = os.environ.get(variavel)
    if not url:
        raise ErroConexao(
            f"{variavel} não definida. Copie .env.example para .env e rode os comandos com "
            "`uv run --env-file .env ...`"
        )
    return url


def criar_engine(url: str | None = None) -> Engine:
    # pool_pre_ping: testa a conexão antes de usar (evita erro com conexão caída por ociosidade).
    # hide_parameters: erros mostram o SQL, mas não os valores (evita despejar dados em logs).
    return create_engine(url or url_do_ambiente(), pool_pre_ping=True, hide_parameters=True)
