"""Caso de uso: coletar séries macro de uma FonteMacro e gravar no banco.

- Incremental com sobreposição: busca a partir de (última data gravada - SOBREPOSICAO), para
  capturar revisões da fonte. O upsert só reescreve o que mudou e conta as revisões.
- Falha parcial: cada indicador tem sua transação. Se um falha, os outros seguem; o erro
  fica registrado na tabela `coletas`.
"""

import logging
import time
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta

from sqlalchemy import Connection, Engine

from trader_ai.banco.series import ResultadoUpsert, gravar_pontos, registrar_coleta, ultima_data
from trader_ai.interfaces import ErroFonte, FonteMacro, IndicadorMacro

log = logging.getLogger(__name__)

SOBREPOSICAO = timedelta(days=90)


@dataclass(frozen=True)
class ResultadoIndicador:
    indicador: IndicadorMacro
    inicio: date
    fim: date
    duracao_ms: int
    resultado: ResultadoUpsert | None = None
    erro: str | None = None


def coletar_macro(
    fonte: FonteMacro,
    nome_fonte: str,
    engine: Engine,
    indicadores: Iterable[IndicadorMacro],
    desde: date,
    hoje: date,
) -> list[ResultadoIndicador]:
    return [_coletar_um(fonte, nome_fonte, engine, ind, desde, hoje) for ind in indicadores]


def _coletar_um(
    fonte: FonteMacro,
    nome_fonte: str,
    engine: Engine,
    indicador: IndicadorMacro,
    desde: date,
    hoje: date,
) -> ResultadoIndicador:
    iniciado_em = datetime.now(UTC)
    t0 = time.monotonic()  # relógio monotônico: não volta no tempo se o relógio do SO mudar
    with engine.connect() as c:
        ultima = ultima_data(c, indicador)
    inicio = max(desde, ultima - SOBREPOSICAO) if ultima else desde

    def ms() -> int:
        return round((time.monotonic() - t0) * 1000)

    def registrar(
        c: Connection, resultado: ResultadoUpsert | None = None, erro: str | None = None
    ) -> None:
        registrar_coleta(
            c,
            fonte=nome_fonte,
            alvo=indicador.value,
            inicio=inicio,
            fim=hoje,
            iniciado_em=iniciado_em,
            duracao_ms=ms(),
            resultado=resultado,
            erro=erro,
        )

    try:
        pontos = fonte.serie(indicador, inicio, hoje)
        # engine.begin(): uma transação; commit no fim do bloco, rollback se algo lançar.
        with engine.begin() as c:
            resultado = gravar_pontos(c, pontos)
            registrar(c, resultado=resultado)
    except ErroFonte as e:
        log.error("%s %s: %s", nome_fonte, indicador.value, e)
        with engine.begin() as c:
            registrar(c, erro=str(e))
        return ResultadoIndicador(indicador, inicio, hoje, ms(), erro=str(e))
    return ResultadoIndicador(indicador, inicio, hoje, ms(), resultado=resultado)
