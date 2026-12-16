"""Caso de uso: coletar a carteira teórica dos índices da B3 e gravar no banco.

Uma coleta (e uma transação) por índice. A fonte só publica a carteira do dia: rodar todo dia
acumula o histórico; rodar duas vezes no mesmo dia não duplica (upsert por índice+data+ticker).
Limite: se a B3 republicar a carteira do mesmo dia sem uma ação, a linha antiga fica (o upsert
não apaga); a soma daquele dia passaria de 100%. Raro: a carteira só muda no rebalanceamento.
"""

from collections.abc import Iterable
from datetime import date
from functools import partial

from sqlalchemy import Engine

from trader_ai.banco.series import gravar_composicao
from trader_ai.coletor.execucao import ResultadoColeta, executar_coleta
from trader_ai.interfaces import FonteIndices, IndiceB3


def coletar_indices(
    fonte: FonteIndices,
    nome_fonte: str,
    engine: Engine,
    indices: Iterable[IndiceB3],
    hoje: date,
) -> list[ResultadoColeta]:
    return [
        executar_coleta(
            engine,
            fonte=nome_fonte,
            alvo=f"composicao_{indice.value.lower()}",
            inicio=hoje,
            fim=hoje,
            buscar=partial(fonte.composicao, indice),
            gravar=gravar_composicao,
        )
        for indice in indices
    ]
