"""Caso de uso: coletar os códigos de negociação (ticker -> CNPJ) do FCA da CVM.

Uma coleta por execução (alvo "codigos_negociacao"): a foto atual, regravada por upsert.
shortcut: código que some do FCA fica com a última linha; só pesa se o mesmo código for
reaproveitado por outra companhia (aí o upsert troca o CNPJ na próxima coleta).
"""

from datetime import date

from sqlalchemy import Engine

from trader_ai.banco.series import gravar_codigos
from trader_ai.coletor.execucao import ResultadoColeta, executar_coleta
from trader_ai.interfaces import FonteCodigosNegociacao


def coletar_codigos(
    fonte: FonteCodigosNegociacao, nome_fonte: str, engine: Engine, hoje: date
) -> ResultadoColeta:
    return executar_coleta(
        engine,
        fonte=nome_fonte,
        alvo="codigos_negociacao",
        inicio=hoje,
        fim=hoje,
        buscar=fonte.codigos,
        gravar=gravar_codigos,
    )
