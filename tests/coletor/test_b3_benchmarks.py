"""Leitor do fechamento diário dos índices (B3, estatísticas históricas), formato de dez/2026."""

import base64
import json
from datetime import date
from decimal import Decimal
from typing import Any

import httpx
import pytest

from trader_ai.coletor.b3_benchmarks import FonteB3Benchmarks, ler_ano
from trader_ai.coletor.http import ClienteHttp, PoliticaRetentativa
from trader_ai.interfaces import ErroFonte, FonteBenchmarks, IndiceB3


def _ano(valores: dict[tuple[int, int], str]) -> Any:
    """Corpo como a API devolve: 31 linhas (dia) x rateValue1..12 (mês), null sem pregão."""
    linhas = [
        {"day": d, **{f"rateValue{m}": valores.get((m, d)) for m in range(1, 13)}}
        for d in range(1, 32)
    ]
    return {"min": {"day": 0}, "max": {"day": 0}, "results": linhas}


def test_converte_formato_brasileiro_e_pula_nulos() -> None:
    corpo = _ano({(12, 15): "162.465,66", (12, 14): "163.550,43", (2, 28): "1.999,05"})
    r = ler_ano(IndiceB3.IBOV, 2026, corpo)
    assert sorted((p.data, p.valor) for p in r) == [
        (date(2026, 2, 28), Decimal("1999.05")),
        (date(2026, 12, 14), Decimal("163550.43")),
        (date(2026, 12, 15), Decimal("162465.66")),
    ]
    assert {(p.indice, p.fonte) for p in r} == {("IBOV", "b3_indices_historico")}


@pytest.mark.parametrize(
    "corpo",
    [
        _ano({(2, 30): "100,00"}),  # 30/02 com valor: formato mudou
        _ano({(1, 2): "abc"}),
        _ano({(1, 2): "0,00"}),
        {"erro": "manutenção"},
        {"results": _ano({})["results"][:30]},  # faltou o dia 31
    ],
)
def test_resposta_inesperada_e_erro(corpo: Any) -> None:
    with pytest.raises(ErroFonte, match="IBOV 2026"):
        ler_ano(IndiceB3.IBOV, 2026, corpo)


def test_fonte_pede_um_ano_por_vez_e_filtra_o_periodo() -> None:
    pedidos: list[dict[str, Any]] = []
    anos = {
        "2025": _ano({(12, 29): "100,00", (12, 1): "90,00"}),
        "2026": _ano({(1, 2): "101,00", (1, 5): "102,00"}),
    }

    def manipulador(request: httpx.Request) -> httpx.Response:
        pedido = json.loads(base64.b64decode(request.url.path.rsplit("/", 1)[1]))
        pedidos.append(pedido)
        return httpx.Response(200, json=anos[pedido["year"]])

    http = ClienteHttp(
        politica=PoliticaRetentativa(tentativas=1),
        transporte=httpx.MockTransport(manipulador),
        dormir=lambda _: None,
    )
    fonte: FonteBenchmarks = FonteB3Benchmarks(http)
    r = fonte.fechamentos(IndiceB3.SMLL, date(2025, 12, 20), date(2026, 1, 4))
    assert [(p.data, p.valor) for p in r] == [
        (date(2025, 12, 29), Decimal("100.00")),
        (date(2026, 1, 2), Decimal("101.00")),
    ]
    assert pedidos == [
        {"index": "SMLL", "language": "pt-br", "year": "2025"},
        {"index": "SMLL", "language": "pt-br", "year": "2026"},
    ]
