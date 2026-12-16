"""Caso de uso: coletar os benchmarks diários (IBOV, SMLL, IDIV e CDI) e gravar no banco.

- Uma coleta (e uma transação) por benchmark; incremental a partir do último dia gravado
  menos SOBREPOSICAO, para pegar revisões (o upsert conta como "alteradas").
- Índices da B3 só até ONTEM: o valor de hoje, se pedido durante o pregão, pode ser parcial.
- CDI: taxa do dia em % (SGS 12, a mesma série de `series_macro.cdi_diario`), sem acumular:
  quem compara com a carteira (performance) compõe a taxa sobre a própria série (calendário
  diferente do pregão). A coluna `valor` mistura pontos (índices) e % a.d. (CDI): ver
  `PontoBenchmark`, inclusive a ressalva de retorno total x preço ajustado (F2.3).
- Agendamento (F7.4): de manhã, D+1. O COTAHIST diário e o fechamento do índice de D só saem
  depois do pregão; rodando de manhã, "ontem" já está publicado e a conferência de calendário
  não acusa falso buraco.
"""

from collections.abc import Iterable, Sequence
from datetime import date, timedelta
from functools import partial

from sqlalchemy import Engine

from trader_ai.banco.series import (
    ResultadoUpsert,
    datas_sem_preco,
    gravar_benchmarks,
    ultima_data_benchmark,
)
from trader_ai.coletor.execucao import ResultadoColeta, executar_coleta
from trader_ai.coletor.macro import SOBREPOSICAO as SOBREPOSICAO_SGS
from trader_ai.interfaces import (
    ErroFonte,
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


def conferir_calendario(engine: Engine, desde: date, ate: date) -> ResultadoColeta:
    """Todo pregão do IBOV entre `desde` e `ate` tem preço? Um dia faltando = buraco silencioso
    (ex.: COTAHIST diário em 404 num dia com pregão). Vira erro em `coletas`, com as datas."""

    def buscar() -> Sequence[date]:
        with engine.connect() as c:
            faltando = datas_sem_preco(c, IndiceB3.IBOV.value, desde, ate)
        if faltando:
            datas = ", ".join(f"{d:%d/%m/%Y}" for d in faltando[:20])
            raise ErroFonte(f"{len(faltando)} pregões do IBOV sem preço: {datas}")
        return []

    return executar_coleta(
        engine,
        fonte="conferencia",
        alvo="conferencia_calendario",
        inicio=desde,
        fim=ate,
        buscar=buscar,
        gravar=lambda _c, _d: ResultadoUpsert(recebidas=0, novas=0, alteradas=0),
    )
