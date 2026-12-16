"""Testes da F1.3: migrações aplicam do zero e as permissões garantem o append-only."""

import uuid
from datetime import date
from typing import Any

import pytest
from alembic import command
from sqlalchemy import inspect, text
from sqlalchemy.exc import ProgrammingError

from tests.banco.apoio import BancoTeste
from trader_ai.banco.modelos import TABELAS_COLETA, TABELAS_HISTORICO, Base

TODAS = sorted(Base.metadata.tables)


def _uma_coluna(tabela: str) -> str:
    return next(iter(Base.metadata.tables[tabela].columns)).name


def _negado(banco: BancoTeste, papel: str, sql: str) -> None:
    with banco.engine(papel).connect() as c, pytest.raises(ProgrammingError, match="permission"):
        c.execute(text(sql))


# ---------------------------------------------------------------- migrações


def test_toda_tabela_e_coleta_ou_historico() -> None:
    assert set(TODAS) >= TABELAS_COLETA
    assert set(TODAS) == TABELAS_COLETA | TABELAS_HISTORICO


def test_upgrade_do_zero_cria_todas_as_tabelas(banco: BancoTeste) -> None:
    tabelas = set(inspect(banco.engine("admin")).get_table_names())
    assert tabelas == {*TODAS, "alembic_version"}


def test_modelos_e_migracoes_em_sincronia(banco: BancoTeste) -> None:
    # Falha se alguém mudou um modelo e não gerou a migração correspondente.
    command.check(banco.alembic)


def test_downgrade_e_upgrade_de_novo(banco: BancoTeste) -> None:
    command.downgrade(banco.alembic, "base")
    assert set(inspect(banco.engine("admin")).get_table_names()) == {"alembic_version"}
    command.upgrade(banco.alembic, "head")
    assert len(inspect(banco.engine("admin")).get_table_names()) == len(TODAS) + 1


# ---------------------------------------------------------------- append-only


@pytest.mark.parametrize("tabela", sorted(TABELAS_HISTORICO))
def test_app_nao_altera_nem_apaga_historico(banco: BancoTeste, tabela: str) -> None:
    coluna = _uma_coluna(tabela)
    _negado(banco, "app", f"UPDATE {tabela} SET {coluna} = {coluna} WHERE false")
    _negado(banco, "app", f"DELETE FROM {tabela} WHERE false")


@pytest.mark.parametrize("tabela", sorted(TABELAS_COLETA))
def test_app_nao_apaga_coleta(banco: BancoTeste, tabela: str) -> None:
    _negado(banco, "app", f"DELETE FROM {tabela} WHERE false")


def test_app_grava_historico(banco: BancoTeste) -> None:
    with banco.engine("app").begin() as c:
        execucao_id = c.execute(
            text(
                "INSERT INTO execucoes (tipo, config_json) VALUES ('diaria', '{}') "
                "RETURNING execucao_id"
            )
        ).scalar_one()
    assert isinstance(execucao_id, uuid.UUID)  # gerado pelo banco (gen_random_uuid)


def test_app_upsert_na_coleta_e_idempotente(banco: BancoTeste) -> None:
    upsert = text(
        "INSERT INTO series_macro (indicador, data, valor, fonte) "
        "VALUES ('selic_meta', '2026-12-09', :v, 'teste') "
        "ON CONFLICT (indicador, data) DO UPDATE SET valor = excluded.valor"
    )
    with banco.engine("app").begin() as c:
        c.execute(upsert, {"v": "10.50"})
        c.execute(upsert, {"v": "10.75"})
        linhas = c.execute(text("SELECT valor FROM series_macro")).scalars().all()
    assert [str(v) for v in linhas] == ["10.75"]


def test_leitura_so_le(banco: BancoTeste) -> None:
    with banco.engine("leitura").connect() as c:
        assert c.execute(text("SELECT count(*) FROM execucoes")).scalar_one() == 0
    _negado(banco, "leitura", "INSERT INTO execucoes (tipo, config_json) VALUES ('diaria', '{}')")


def test_app_nao_mexe_na_versao_do_esquema(banco: BancoTeste) -> None:
    _negado(banco, "app", "DELETE FROM alembic_version")


def test_upsert_divide_em_lotes_pelo_numero_de_colunas(
    banco: BancoTeste, monkeypatch: pytest.MonkeyPatch
) -> None:
    from trader_ai.banco import series
    from trader_ai.banco.modelos import SerieMacro

    tamanhos: list[int] = []
    lotes_original = series._lotes

    def espiao(linhas: Any, tamanho: int) -> Any:
        for lote in lotes_original(linhas, tamanho):
            tamanhos.append(len(lote))
            yield lote

    colunas = len(SerieMacro.__table__.columns)  # 5
    monkeypatch.setattr(series, "MAX_PARAMETROS", 2 * colunas + 1)  # cabem 2 linhas por lote
    monkeypatch.setattr(series, "_lotes", espiao)
    linhas = [
        {"indicador": "x", "data": date(2026, 1, d), "valor": d, "fonte": "f"} for d in range(1, 6)
    ]
    with banco.engine("app").begin() as c:
        r = series._upsert(c, SerieMacro.__table__, linhas, valores=["valor"])
    assert tamanhos == [2, 2, 1]
    assert (r.recebidas, r.novas) == (5, 5)
