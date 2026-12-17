"""Caso de uso: coletar os demonstrativos da CVM (DFP e ITR) e gravar no banco.

Uma coleta (e uma transação) por documento e ano: alvo "dfp_2025", "itr_2026"... e, do mesmo
ZIP (a fonte guarda o último baixado), a composição do capital: "capital_dfp_2025"...
shortcut: DFP e ITR gravam na mesma chave (cnpj, data_referencia) da composição: se os dois
trouxerem a mesma data, vale o último gravado (hoje o ITR não traz 31/12; rever se trouxer).
Anos (prazos da CVM: DFP até 31/03, ITR do 1º trimestre até 15/05):
- DFP: os ANOS_DFP últimos exercícios já publicados;
- ITR: o ano do último ITR publicado e o anterior (o 4º trimestre = DFP - acumulado do 3º ITR).
Os anos mais recentes (último DFP e os dois ITR) são recoletados a cada execução: a CVM
acrescenta quem entrega atrasado e as reapresentações. Os mais antigos, uma vez coletados com
sucesso, são pulados.
shortcut: reapresentação que remove uma conta deixa a linha antiga no banco (o upsert não apaga);
raro, rever se a conferência com a bolsai mostrar diferença.
"""

from collections.abc import Callable, Sequence
from datetime import date
from functools import partial

from sqlalchemy import Connection, Engine

from trader_ai.banco.series import (
    ResultadoUpsert,
    coletado,
    gravar_composicao_capital,
    gravar_demonstrativos,
)
from trader_ai.coletor.execucao import ResultadoColeta, executar_coleta
from trader_ai.interfaces import FonteBalancos

# 6 balanços = 5 intervalos: o CAGR de 5 anos da rubrica precisa do ano inicial também.
ANOS_DFP = 6


def anos_a_coletar(hoje: date) -> list[tuple[str, int]]:
    ultimo_dfp = hoje.year - 1 if hoje.month >= 4 else hoje.year - 2
    ultimo_itr = hoje.year if hoje.month >= 6 else hoje.year - 1
    dfp = [("dfp", ano) for ano in range(ultimo_dfp - ANOS_DFP + 1, ultimo_dfp + 1)]
    return [*dfp, ("itr", ultimo_itr - 1), ("itr", ultimo_itr)]


def coletar_balancos(
    fonte: FonteBalancos, nome_fonte: str, engine: Engine, hoje: date
) -> list[ResultadoColeta]:
    alvos = anos_a_coletar(hoje)
    recentes = {alvos[ANOS_DFP - 1], alvos[-2], alvos[-1]}
    resultados: list[ResultadoColeta] = []
    for doc, ano in alvos:
        trimestral, recente = doc == "itr", (doc, ano) in recentes
        coleta = partial(_coletar, engine, nome_fonte, ano, recente)
        resultados += coleta(
            f"{doc}_{ano}", partial(fonte.demonstrativos, ano, trimestral), gravar_demonstrativos
        )
        resultados += coleta(
            f"capital_{doc}_{ano}",
            partial(fonte.composicao_capital, ano, trimestral),
            gravar_composicao_capital,
        )
    return resultados


def _coletar[T](
    engine: Engine,
    nome_fonte: str,
    ano: int,
    recente: bool,
    alvo: str,
    buscar: Callable[[], Sequence[T]],
    gravar: Callable[[Connection, Sequence[T]], ResultadoUpsert],
) -> list[ResultadoColeta]:
    """Ano antigo já coletado com sucesso é pulado; o recente é sempre recoletado."""
    if not recente:
        with engine.connect() as c:
            if coletado(c, alvo):
                return []
    return [
        executar_coleta(
            engine,
            fonte=nome_fonte,
            alvo=alvo,
            inicio=date(ano, 1, 1),
            fim=date(ano, 12, 31),
            buscar=buscar,
            gravar=gravar,
        )
    ]
