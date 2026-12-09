"""Persistência das séries macro e do registro de coletas."""

from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from datetime import date, datetime

from sqlalchemy import Boolean, Connection, func, literal_column, select
from sqlalchemy.dialects.postgresql import insert

from trader_ai.banco.modelos import Coleta, SerieMacro
from trader_ai.interfaces import IndicadorMacro, PontoMacro

LOTE = 5000  # linhas por INSERT (o Postgres limita parâmetros por comando a 65535)


@dataclass(frozen=True)
class ResultadoUpsert:
    recebidas: int
    novas: int
    alteradas: int

    @property
    def iguais(self) -> int:
        return self.recebidas - self.novas - self.alteradas


def ultima_data(conexao: Connection, indicador: IndicadorMacro) -> date | None:
    consulta = select(func.max(SerieMacro.data)).where(SerieMacro.indicador == indicador.value)
    return conexao.execute(consulta).scalar_one()


def gravar_pontos(conexao: Connection, pontos: Sequence[PontoMacro]) -> ResultadoUpsert:
    """Upsert idempotente por (indicador, data).

    - linha nova -> INSERT
    - valor mudou (revisão da fonte) -> UPDATE
    - valor igual -> nada (o WHERE do DO UPDATE impede a escrita)
    `xmax = 0` no RETURNING identifica linhas recém-inseridas (truque padrão do Postgres).
    """
    novas = alteradas = 0
    for lote in _lotes(pontos):
        stmt = insert(SerieMacro).values(
            [
                {"indicador": p.indicador.value, "data": p.data, "valor": p.valor, "fonte": p.fonte}
                for p in lote
            ]
        )
        upsert = stmt.on_conflict_do_update(
            index_elements=[SerieMacro.indicador, SerieMacro.data],
            set_={
                "valor": stmt.excluded.valor,
                "fonte": stmt.excluded.fonte,
                "coletado_em": func.now(),
            },
            where=SerieMacro.valor.is_distinct_from(stmt.excluded.valor),
        ).returning(literal_column("xmax = 0", Boolean).label("inserida"))
        for (inserida,) in conexao.execute(upsert):
            if inserida:
                novas += 1
            else:
                alteradas += 1
    return ResultadoUpsert(recebidas=len(pontos), novas=novas, alteradas=alteradas)


def registrar_coleta(
    conexao: Connection,
    *,
    fonte: str,
    alvo: str,
    inicio: date | None,
    fim: date | None,
    iniciado_em: datetime,
    duracao_ms: int,
    resultado: ResultadoUpsert | None = None,
    erro: str | None = None,
) -> None:
    conexao.execute(
        insert(Coleta).values(
            fonte=fonte,
            alvo=alvo,
            inicio=inicio,
            fim=fim,
            status="erro" if erro else "sucesso",
            linhas_recebidas=resultado.recebidas if resultado else 0,
            linhas_novas=resultado.novas if resultado else 0,
            linhas_alteradas=resultado.alteradas if resultado else 0,
            duracao_ms=duracao_ms,
            mensagem=erro,
            iniciado_em=iniciado_em,
        )
    )


def _lotes(pontos: Sequence[PontoMacro]) -> Iterator[Sequence[PontoMacro]]:
    for i in range(0, len(pontos), LOTE):
        yield pontos[i : i + LOTE]
