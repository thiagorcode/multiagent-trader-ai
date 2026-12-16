"""Caso de uso: coletar o cadastro de companhias abertas da CVM (setor de cada empresa).

Uma coleta por execução (alvo "cadastro_cvm"): o arquivo é a foto atual, regravada por upsert.
shortcut: empresa que sai do cadastro (cancelada) fica com a última linha; o mapa só a usa se
ainda houver balanço dela, e o setor antigo continua válido para esse balanço.
"""

from datetime import date

from sqlalchemy import Engine

from trader_ai.banco.series import gravar_empresas
from trader_ai.coletor.execucao import ResultadoColeta, executar_coleta
from trader_ai.interfaces import FonteCadastro


def coletar_cadastro(
    fonte: FonteCadastro, nome_fonte: str, engine: Engine, hoje: date
) -> ResultadoColeta:
    return executar_coleta(
        engine,
        fonte=nome_fonte,
        alvo="cadastro_cvm",
        inicio=hoje,
        fim=hoje,
        buscar=fonte.empresas,
        gravar=gravar_empresas,
    )
