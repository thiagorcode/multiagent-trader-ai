"""Caso de uso: coletar séries macro de uma FonteMacro e gravar no banco.

- Incremental com sobreposição: busca a partir de (última data gravada - SOBREPOSICAO), para
  capturar revisões da fonte. O upsert só reescreve o que mudou e conta as revisões.
- Falha parcial: cada indicador tem sua transação (ver `executar_coleta`).
"""

from collections.abc import Iterable
from datetime import date, timedelta
from functools import partial  # fixa os argumentos agora; a coleta chama depois

from sqlalchemy import Engine

from trader_ai.banco.modelos import SerieMacro
from trader_ai.banco.series import gravar_pontos, ultima_data
from trader_ai.coletor.execucao import ResultadoColeta, executar_coleta
from trader_ai.interfaces import FonteMacro, IndicadorMacro

SOBREPOSICAO = timedelta(days=90)


def coletar_macro(
    fonte: FonteMacro,
    nome_fonte: str,
    engine: Engine,
    indicadores: Iterable[IndicadorMacro],
    desde: date,
    hoje: date,
) -> list[ResultadoColeta]:
    resultados = []
    for indicador in indicadores:
        with engine.connect() as c:
            ultima = ultima_data(c, SerieMacro, indicador.value)
        inicio = max(desde, ultima - SOBREPOSICAO) if ultima else desde
        resultados.append(
            executar_coleta(
                engine,
                fonte=nome_fonte,
                alvo=indicador.value,
                inicio=inicio,
                fim=hoje,
                buscar=partial(fonte.serie, indicador, inicio, hoje),
                gravar=gravar_pontos,
            )
        )
    return resultados
