"""Execução de uma coleta de um alvo (ex.: um indicador), comum a todos os coletores.

- Uma transação por alvo: os dados e a linha em `coletas` são gravados juntos ou nada.
- Falha parcial: `ErroFonte` vira um registro de erro em `coletas` e o resultado volta com
  `erro`; quem chama segue para o próximo alvo.
"""

import logging
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime

from sqlalchemy import Connection, Engine

from trader_ai.banco.series import ResultadoUpsert, registrar_coleta
from trader_ai.interfaces import ErroFonte

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class ResultadoColeta:
    alvo: str
    inicio: date
    fim: date
    duracao_ms: int
    resultado: ResultadoUpsert | None = None
    erro: str | None = None


def executar_coleta[T](
    engine: Engine,
    *,
    fonte: str,
    alvo: str,
    inicio: date,
    fim: date,
    buscar: Callable[[], Sequence[T]],
    gravar: Callable[[Connection, Sequence[T]], ResultadoUpsert],
) -> ResultadoColeta:
    iniciado_em = datetime.now(UTC)
    t0 = time.monotonic()  # relógio monotônico: não volta no tempo se o relógio do SO mudar

    def ms() -> int:
        return round((time.monotonic() - t0) * 1000)

    def registrar(
        c: Connection, resultado: ResultadoUpsert | None = None, erro: str | None = None
    ) -> None:
        registrar_coleta(
            c,
            fonte=fonte,
            alvo=alvo,
            inicio=inicio,
            fim=fim,
            iniciado_em=iniciado_em,
            duracao_ms=ms(),
            resultado=resultado,
            erro=erro,
        )

    try:
        dados = buscar()
        # engine.begin(): uma transação; commit no fim do bloco, rollback se algo lançar.
        with engine.begin() as c:
            resultado = gravar(c, dados)
            registrar(c, resultado=resultado)
    except ErroFonte as e:
        log.error("%s %s: %s", fonte, alvo, e)
        with engine.begin() as c:
            registrar(c, erro=str(e))
        return ResultadoColeta(alvo, inicio, fim, ms(), erro=str(e))
    return ResultadoColeta(alvo, inicio, fim, ms(), resultado=resultado)
