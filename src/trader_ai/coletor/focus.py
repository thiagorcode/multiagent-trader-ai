"""Caso de uso: coletar as expectativas do Boletim Focus e gravar no banco.

Mesmo padrão de `coletar_macro`: incremental com sobreposição e uma transação por indicador.
A sobreposição é menor: o Focus raramente revisa pesquisas antigas.
"""

from collections.abc import Iterable
from datetime import date, timedelta
from functools import partial  # fixa os argumentos agora; a coleta chama depois

from sqlalchemy import Engine

from trader_ai.banco.modelos import ExpectativaFocus
from trader_ai.banco.series import gravar_expectativas, ultima_data
from trader_ai.coletor.execucao import ResultadoColeta, executar_coleta
from trader_ai.interfaces import FonteExpectativas, IndicadorFocus

SOBREPOSICAO = timedelta(days=30)


def coletar_focus(
    fonte: FonteExpectativas,
    nome_fonte: str,
    engine: Engine,
    indicadores: Iterable[IndicadorFocus],
    desde: date,
    hoje: date,
) -> list[ResultadoColeta]:
    resultados = []
    for indicador in indicadores:
        with engine.connect() as c:
            ultima = ultima_data(c, ExpectativaFocus, indicador.value)
        inicio = max(desde, ultima - SOBREPOSICAO) if ultima else desde
        resultados.append(
            executar_coleta(
                engine,
                fonte=nome_fonte,
                alvo=indicador.value,
                inicio=inicio,
                fim=hoje,
                buscar=partial(fonte.expectativas_anuais, indicador, inicio, hoje),
                gravar=gravar_expectativas,
            )
        )
    return resultados
