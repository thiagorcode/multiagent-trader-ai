"""Caso de uso: coletar os demonstrativos da CVM (DFP e ITR) e gravar no banco.

Uma coleta (e uma transação) por documento e ano: alvo "dfp_2025", "itr_2026"...
Anos (prazos da CVM: DFP até 31/03, ITR do 1º trimestre até 15/05):
- DFP: os ANOS_DFP últimos exercícios já publicados;
- ITR: o ano do último ITR publicado e o anterior (o 4º trimestre = DFP - acumulado do 3º ITR).
Os anos mais recentes (último DFP e os dois ITR) são recoletados a cada execução: a CVM
acrescenta quem entrega atrasado e as reapresentações. Os mais antigos, uma vez coletados com
sucesso, são pulados.
shortcut: reapresentação que remove uma conta deixa a linha antiga no banco (o upsert não apaga);
raro, rever se a conferência com a bolsai mostrar diferença.
"""

from datetime import date
from functools import partial

from sqlalchemy import Engine

from trader_ai.banco.series import coletado, gravar_demonstrativos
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
    resultados = []
    for doc, ano in alvos:
        alvo = f"{doc}_{ano}"
        if (doc, ano) not in recentes:
            with engine.connect() as c:
                if coletado(c, alvo):
                    continue
        resultados.append(
            executar_coleta(
                engine,
                fonte=nome_fonte,
                alvo=alvo,
                inicio=date(ano, 1, 1),
                fim=date(ano, 12, 31),
                buscar=partial(fonte.demonstrativos, ano, doc == "itr"),
                gravar=gravar_demonstrativos,
            )
        )
    return resultados
