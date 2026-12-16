"""Leituras para montar o universo de ativos (gravação em series.gravar_ativos).

`universo_atual` é a única leitura de `ativos` para quem consome o universo (filtros, agentes,
dashboard): devolve só as linhas da montagem mais recente.
"""

from collections import defaultdict
from collections.abc import Collection
from datetime import date
from decimal import Decimal

from sqlalchemy import Connection, func, select

from trader_ai.banco.modelos import (
    Ativo,
    CodigoNegociacaoCvm,
    ComposicaoIndice,
    EmpresaCvm,
    PrecoDiario,
)
from trader_ai.interfaces import AtivoUniverso, CodigoNegociacao, EmpresaCadastro


def composicao_recente(
    conexao: Connection, indices: Collection[str]
) -> tuple[dict[str, date], dict[str, frozenset[str]]]:
    """Carteira mais recente de cada índice: (índice -> data, ticker -> índices)."""
    recente = (
        select(ComposicaoIndice.indice, func.max(ComposicaoIndice.data).label("data"))
        .where(ComposicaoIndice.indice.in_(indices))
        .group_by(ComposicaoIndice.indice)
        .subquery()
    )
    linhas = conexao.execute(
        select(ComposicaoIndice.ticker, ComposicaoIndice.indice, recente.c.data).join(
            recente,
            (ComposicaoIndice.indice == recente.c.indice)
            & (ComposicaoIndice.data == recente.c.data),
        )
    ).all()
    por_ticker: dict[str, set[str]] = defaultdict(set)
    datas: dict[str, date] = {}
    for ticker, indice, data in linhas:
        por_ticker[ticker].add(indice)
        datas[indice] = data
    return datas, {t: frozenset(i) for t, i in por_ticker.items()}


def codigos(conexao: Connection, tickers: Collection[str]) -> dict[str, CodigoNegociacao]:
    t = CodigoNegociacaoCvm
    consulta = select(t.ticker, t.cnpj, t.nome, t.inicio_listagem, t.fonte).where(
        t.ticker.in_(tickers)
    )
    return {r.ticker: CodigoNegociacao(*r) for r in conexao.execute(consulta)}


def empresas(conexao: Connection) -> dict[str, EmpresaCadastro]:
    e = EmpresaCvm
    consulta = select(e.cnpj, e.cd_cvm, e.nome, e.setor, e.fonte)
    return {r.cnpj: EmpresaCadastro(*r) for r in conexao.execute(consulta)}


def primeira_negociacao(conexao: Connection, tickers: Collection[str]) -> dict[str, date]:
    consulta = (
        select(PrecoDiario.ticker, func.min(PrecoDiario.data))
        .where(PrecoDiario.ticker.in_(tickers))
        .group_by(PrecoDiario.ticker)
    )
    return {ticker: data for ticker, data in conexao.execute(consulta)}


def volumes_ultimos_pregoes(
    conexao: Connection, tickers: Collection[str], pregoes: int
) -> tuple[list[date], dict[str, list[Decimal | None]]]:
    """Os últimos `pregoes` dias com algum negócio no mercado (datas distintas em
    precos_diarios) e o volume de cada ticker nos dias em que ele negociou."""
    datas = list(
        conexao.execute(
            select(PrecoDiario.data).distinct().order_by(PrecoDiario.data.desc()).limit(pregoes)
        ).scalars()
    )
    volumes: dict[str, list[Decimal | None]] = defaultdict(list)
    if datas:
        consulta = select(PrecoDiario.ticker, PrecoDiario.volume_financeiro).where(
            PrecoDiario.ticker.in_(tickers), PrecoDiario.data >= min(datas)
        )
        for ticker, volume in conexao.execute(consulta):
            volumes[ticker].append(volume)
    return datas, dict(volumes)


def tickers_gravados(conexao: Connection) -> set[str]:
    return set(conexao.execute(select(Ativo.ticker)).scalars())


def universo_atual(conexao: Connection) -> list[AtivoUniverso]:
    """Universo da montagem mais recente (aprovados e excluídos; filtre por `aprovado`)."""
    a = Ativo
    consulta = (
        select(
            a.ticker,
            a.data_referencia,
            a.cnpj,
            a.nome,
            a.setor_cvm,
            a.setor,
            a.motivo_sem_setor,
            a.is_small_cap,
            a.liquidez_media,
            a.listado_desde,
            a.motivo_exclusao,
            a.alerta,
            a.fonte,
        )
        .where(a.data_referencia == select(func.max(a.data_referencia)).scalar_subquery())
        .order_by(a.ticker)
    )
    return [AtivoUniverso(**r._mapping) for r in conexao.execute(consulta)]
