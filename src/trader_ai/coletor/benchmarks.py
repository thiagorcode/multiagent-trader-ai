"""Caso de uso: coletar os benchmarks diários (IBOV, SMLL, IDIV e CDI) e gravar no banco.

- Uma coleta (e uma transação) por benchmark; incremental a partir do último dia gravado
  menos SOBREPOSICAO, para pegar revisões (o upsert conta como "alteradas").
- Índices da B3 só até ONTEM: o valor de hoje, se pedido durante o pregão, pode ser parcial.
- CDI: taxa do dia em % (SGS 12, a mesma série de `series_macro.cdi_diario`), sem acumular:
  quem compara com a carteira (performance) compõe a taxa.
"""

from collections.abc import Iterable, Sequence
from datetime import date, timedelta
from functools import partial

from sqlalchemy import Engine

from trader_ai.banco.series import gravar_benchmarks, ultima_data_benchmark
from trader_ai.coletor.execucao import ResultadoColeta, executar_coleta
from trader_ai.coletor.macro import SOBREPOSICAO as SOBREPOSICAO_SGS
from trader_ai.interfaces import (
    FonteBenchmarks,
    FonteMacro,
    IndicadorMacro,
    IndiceB3,
    PontoBenchmark,
)

SOBREPOSICAO = timedelta(days=7)
CDI = "CDI"


def coletar_benchmarks(
    fonte_indices: FonteBenchmarks,
    nome_fonte_indices: str,
    fonte_macro: FonteMacro,
    nome_fonte_macro: str,
    engine: Engine,
    indices: Iterable[IndiceB3],
    desde: date,
    hoje: date,
) -> list[ResultadoColeta]:
    resultados = []
    ontem = hoje - timedelta(days=1)
    for indice in indices:
        inicio = _inicio(engine, indice.value, desde, SOBREPOSICAO)
        resultados.append(
            executar_coleta(
                engine,
                fonte=nome_fonte_indices,
                alvo=f"benchmark_{indice.value.lower()}",
                inicio=inicio,
                fim=ontem,
                buscar=partial(fonte_indices.fechamentos, indice, inicio, ontem),
                gravar=gravar_benchmarks,
            )
        )
    # Mesma sobreposição de `coletar_macro`: uma revisão do SGS chega aqui e em series_macro.
    inicio = _inicio(engine, CDI, desde, SOBREPOSICAO_SGS)
    resultados.append(
        executar_coleta(
            engine,
            fonte=nome_fonte_macro,
            alvo="benchmark_cdi",
            inicio=inicio,
            fim=hoje,
            buscar=partial(_cdi, fonte_macro, inicio, hoje),
            gravar=gravar_benchmarks,
        )
    )
    return resultados


def _inicio(engine: Engine, indice: str, desde: date, sobreposicao: timedelta) -> date:
    with engine.connect() as c:
        ultima = ultima_data_benchmark(c, indice)
    return max(desde, ultima - sobreposicao) if ultima else desde


def _cdi(fonte: FonteMacro, inicio: date, fim: date) -> Sequence[PontoBenchmark]:
    return [
        PontoBenchmark(CDI, p.data, p.valor, p.fonte)
        for p in fonte.serie(IndicadorMacro.CDI_DIARIO, inicio, fim)
    ]
