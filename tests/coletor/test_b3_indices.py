"""Adaptador da carteira teórica dos índices contra respostas no formato real (dez/2026)."""

import base64
import json
from datetime import date
from decimal import Decimal
from typing import Any

import httpx
import pytest

from trader_ai.coletor.b3_indices import FonteB3Indices
from trader_ai.coletor.http import ClienteHttp, PoliticaRetentativa
from trader_ai.interfaces import ErroFonte, FonteIndices, IndiceB3


def _item(cod: str, part: str, qtd: str = "478.975.645") -> dict[str, Any]:
    return {
        "segment": None,
        "cod": cod,
        "asset": "NOME",
        "type": "ON  NM",
        "part": part,
        "partAcum": None,
        "theoricalQty": qtd,
    }


def _pagina(itens: list[Any], total: int, paginas: int = 1, dia: str = "15/12/26") -> Any:
    return {
        "page": {"pageNumber": 1, "pageSize": 200, "totalRecords": total, "totalPages": paginas},
        "header": {"date": dia, "part": "100,000"},
        "results": itens,
    }


def _fonte(paginas: list[Any]) -> tuple[FonteB3Indices, list[dict[str, Any]]]:
    pedidos: list[dict[str, Any]] = []

    def manipulador(request: httpx.Request) -> httpx.Response:
        pedido = json.loads(base64.b64decode(request.url.path.rsplit("/", 1)[1]))
        pedidos.append(pedido)
        return httpx.Response(200, json=paginas[pedido["pageNumber"] - 1])

    http = ClienteHttp(
        politica=PoliticaRetentativa(tentativas=1),
        transporte=httpx.MockTransport(manipulador),
        dormir=lambda _: None,
    )
    return FonteB3Indices(http), pedidos


def test_converte_numeros_brasileiros_e_data() -> None:
    fonte: FonteIndices
    fonte, pedidos = _fonte(
        [_pagina([_item("ALOS3", "0,562"), _item("VALE3", "99,438", "4.043.349.180")], 2)]
    )
    r = fonte.composicao(IndiceB3.IBOV)
    assert [(p.ticker, p.participacao) for p in r] == [
        ("ALOS3", Decimal("0.562")),
        ("VALE3", Decimal("99.438")),
    ]
    assert r[1].quantidade_teorica == 4_043_349_180
    assert r[0].data == date(2026, 12, 15) and r[0].indice == IndiceB3.IBOV
    assert pedidos[0]["index"] == "IBOV"


def test_percorre_todas_as_paginas() -> None:
    fonte, pedidos = _fonte(
        [
            _pagina([_item("A3", "60,000")], 2, paginas=2),
            _pagina([_item("B3", "40,000")], 2, paginas=2),
        ]
    )
    assert [p.ticker for p in fonte.composicao(IndiceB3.SMLL)] == ["A3", "B3"]
    assert [p["pageNumber"] for p in pedidos] == [1, 2]


def test_faltando_acao_e_erro() -> None:
    fonte, _ = _fonte([_pagina([_item("A3", "100,000")], total=2)])
    with pytest.raises(ErroFonte, match="anunciou 2"):
        fonte.composicao(IndiceB3.IDIV)


def test_soma_longe_de_100_e_erro() -> None:
    fonte, _ = _fonte([_pagina([_item("A3", "60,000"), _item("B3", "30,000")], 2)])
    with pytest.raises(ErroFonte, match="somam 90"):
        fonte.composicao(IndiceB3.IBOV)


def test_ticker_repetido_e_erro() -> None:
    fonte, _ = _fonte([_pagina([_item("A3", "50,000"), _item("A3", "50,000")], 2)])
    with pytest.raises(ErroFonte, match="repetido"):
        fonte.composicao(IndiceB3.IBOV)


def test_paginas_de_dias_diferentes_e_erro() -> None:
    fonte, _ = _fonte(
        [
            _pagina([_item("A3", "60,000")], 2, paginas=2),
            _pagina([_item("B3", "40,000")], 2, paginas=2, dia="16/12/26"),
        ]
    )
    with pytest.raises(ErroFonte, match="mudou de data"):
        fonte.composicao(IndiceB3.IBOV)


@pytest.mark.parametrize(
    "item",
    [_item("A3", "abc"), _item("A3", "NaN"), {"cod": "A3"}, None, _item("A3", "100,000", "x")],
)
def test_item_invalido_e_erro(item: dict[str, Any] | None) -> None:
    fonte, _ = _fonte([_pagina([item], 1)])
    with pytest.raises(ErroFonte, match="item inválido"):
        fonte.composicao(IndiceB3.IBOV)


def test_resposta_sem_cabecalho_e_erro() -> None:
    fonte, _ = _fonte([{"erro": "manutenção"}])
    with pytest.raises(ErroFonte, match="resposta inesperada"):
        fonte.composicao(IndiceB3.IBOV)
