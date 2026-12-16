"""Caso de uso: coletar as métricas prudenciais dos bancos (IF.data) dos últimos N trimestres.

Um alvo por trimestre ("ifdata:202506"), uma transação cada. Sempre recoleta os N trimestres:
o BCB revisa o IF.data e o upsert só conta o que mudou. O trimestre mais recente pode ainda não
ter sido publicado (o BCB publica ~2-3 meses depois): vazio no começo é pulado; vazio depois de
um trimestre publicado é buraco na série e vira erro.
"""

from datetime import date, timedelta

from sqlalchemy import Engine

from trader_ai.banco.series import gravar_prudenciais
from trader_ai.coletor.execucao import ResultadoColeta, executar_coleta
from trader_ai.interfaces import ErroFonte, FontePrudencial, IndicadorPrudencial

# shortcut: aceita até 2 trimestres recentes ainda não publicados; se o BCB atrasar mais que
# isso, a coleta traz menos de N trimestres (visível no resumo). Aumentar se acontecer.
NAO_PUBLICADOS_MAX = 2


def coletar_prudencial(
    fonte: FontePrudencial, nome_fonte: str, engine: Engine, trimestres: int, hoje: date
) -> list[ResultadoColeta]:
    resultados: list[ResultadoColeta] = []
    publicados = 0
    for fim in _fins_de_trimestre(hoje, trimestres + NAO_PUBLICADOS_MAX):
        if publicados == trimestres:
            break

        def buscar(fim: date = fim, exigir: bool = publicados > 0) -> list[IndicadorPrudencial]:
            dados = list(fonte.indicadores(fim))
            if not dados and exigir:
                raise ErroFonte(f"IF.data {fim:%Y%m}: vazio, mas trimestre posterior já publicado")
            return dados

        r = executar_coleta(
            engine,
            fonte=nome_fonte,
            alvo=f"ifdata:{fim:%Y%m}",
            inicio=fim,
            fim=fim,
            buscar=buscar,
            gravar=gravar_prudenciais,
        )
        if r.erro or (r.resultado and r.resultado.recebidas):
            publicados += 1  # erro conta: o trimestre existe (ou devia), só falhou agora
        resultados.append(r)
    return resultados


def _fins_de_trimestre(hoje: date, n: int) -> list[date]:
    """Os n últimos fins de trimestre anteriores a hoje, do mais recente para o mais antigo."""
    fim = date(hoje.year, (hoje.month - 1) // 3 * 3 + 1, 1) - timedelta(days=1)
    fins = []
    for _ in range(n):
        fins.append(fim)
        fim = date(fim.year, fim.month - 2, 1) - timedelta(days=1)
    return fins
