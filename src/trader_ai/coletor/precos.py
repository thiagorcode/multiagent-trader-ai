"""Caso de uso: coletar cotações diárias de uma FontePrecos e gravar no banco.

Uma coleta (e uma transação) por ano: um ano com problema não desfaz os outros, e o registro
em `coletas` diz qual ano falhou. A decisão é por ano, para um ano que falhou ser refeito na
próxima execução (com um "último pregão" global, o buraco ficaria para sempre):
- nenhuma coleta com sucesso começando em max(desde, 01/01) ou antes: o ano inteiro desde ali
  (cobre um `--desde` mais antigo que o da primeira carga);
- ano passado que já tem também coleta com sucesso até 31/12 FEITA DEPOIS de 31/12 (relógio de
  São Paulo): pulado. Uma rodada no próprio 31/12 grava fim = 31/12 mas não fecha o ano: o
  pregão de 30 ou 31/12 pode ainda não ter sido publicado;
- senão: a partir do último pregão gravado naquele ano - SOBREPOSICAO.
"""

from datetime import date, datetime, timedelta
from functools import partial
from zoneinfo import ZoneInfo

from sqlalchemy import Engine

from trader_ai.banco.series import coletado, gravar_cotacoes, ultima_data_precos
from trader_ai.coletor.execucao import ResultadoColeta, executar_coleta
from trader_ai.interfaces import FontePrecos

# Cobre fim de semana e feriado. Visto em dez/2026: o anual e o diário do mesmo dia podem
# divergir no volume (08/12: 6 papéis, < 3%, fechamento igual); na sobreposição vale o último lido.
SOBREPOSICAO = timedelta(days=7)
FUSO_B3 = ZoneInfo("America/Sao_Paulo")


def coletar_precos(
    fonte: FontePrecos, nome_fonte: str, engine: Engine, desde: date, hoje: date
) -> list[ResultadoColeta]:
    resultados = []
    for ano in range(desde.year, hoje.year + 1):
        alvo, fim_ano = f"cotacoes_{ano}", date(ano, 12, 31)
        desde_ano = max(desde, date(ano, 1, 1))
        with engine.connect() as c:
            carregado = coletado(c, alvo, desde=desde_ano)
            virada = datetime(ano + 1, 1, 1, tzinfo=FUSO_B3)
            if (
                carregado
                and fim_ano < hoje
                and coletado(c, alvo, ate=fim_ano, iniciada_desde=virada)
            ):
                continue
            ultima = ultima_data_precos(c, ano) if carregado else None
        inicio = max(desde_ano, ultima - SOBREPOSICAO) if ultima else desde_ano
        fim = min(hoje, fim_ano)
        resultados.append(
            executar_coleta(
                engine,
                fonte=nome_fonte,
                alvo=alvo,
                inicio=inicio,
                fim=fim,
                buscar=partial(fonte.cotacoes, inicio, fim),
                gravar=gravar_cotacoes,
            )
        )
    return resultados
