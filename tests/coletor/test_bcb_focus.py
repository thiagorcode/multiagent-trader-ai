"""Adaptador do Focus contra respostas no formato real da API Olinda (observado em dez/2026)."""

from datetime import date
from decimal import Decimal
from typing import Any

import httpx
import pytest

from trader_ai.coletor.bcb_focus import FonteBcbFocus
from trader_ai.coletor.http import ClienteHttp, PoliticaRetentativa
from trader_ai.interfaces import ErroFonte, FonteExpectativas, IndicadorFocus

IPCA = IndicadorFocus.IPCA
INI, FIM = date(2026, 12, 1), date(2026, 12, 11)


def _item(data: str = "2026-12-11", ano: str = "2027", mediana: Any = 5.3188) -> dict[str, Any]:
    return {
        "Data": data,
        "DataReferencia": ano,
        "Mediana": mediana,
        "numeroRespondentes": 40,
    }


def _fonte(corpo: Any) -> tuple[FonteBcbFocus, list[httpx.Request]]:
    pedidos: list[httpx.Request] = []

    def manipulador(request: httpx.Request) -> httpx.Response:
        pedidos.append(request)
        return httpx.Response(200, json=corpo)

    http = ClienteHttp(
        politica=PoliticaRetentativa(tentativas=1),
        transporte=httpx.MockTransport(manipulador),
        dormir=lambda _: None,
    )
    return FonteBcbFocus(http), pedidos


def test_satisfaz_a_porta() -> None:
    fonte: FonteExpectativas = _fonte({"value": []})[0]  # mypy confere o Protocol aqui
    assert fonte.expectativas_anuais(IPCA, INI, FIM) == []


def test_converte_para_decimal_exato_e_ano_inteiro() -> None:
    fonte, _ = _fonte({"value": [_item(mediana=5.3188), _item(ano="2026", mediana=0.1)]})
    r = fonte.expectativas_anuais(IPCA, INI, FIM)
    assert [(e.ano_referencia, e.mediana) for e in r] == [
        (2026, Decimal("0.1")),  # Decimal(0.1) daria 0.1000000000000000055...
        (2027, Decimal("5.3188")),
    ]
    assert r[0].data == date(2026, 12, 11) and r[0].respondentes == 40
    assert r[0].fonte == "bcb_focus"


def test_filtro_odata_pede_indicador_base_e_periodo() -> None:
    fonte, pedidos = _fonte({"value": []})
    fonte.expectativas_anuais(IndicadorFocus.CAMBIO, INI, FIM)
    filtro = pedidos[0].url.params["$filter"]
    assert "Indicador eq 'Câmbio'" in filtro
    assert "baseCalculo eq 0" in filtro
    assert "Data ge '2026-12-01'" in filtro and "Data le '2026-12-11'" in filtro


def test_espaco_da_query_vai_como_por_cento_20() -> None:
    """Regressão: com "+" no lugar do espaço, a API real responde 400 (visto em dez/2026)."""
    fonte, pedidos = _fonte({"value": []})
    fonte.expectativas_anuais(IPCA, INI, FIM)
    query = pedidos[0].url.query.decode()
    assert "Indicador%20eq%20" in query and "+" not in query


def test_periodo_invertido_nao_chama_a_api() -> None:
    fonte, pedidos = _fonte({"value": []})
    assert fonte.expectativas_anuais(IPCA, FIM, INI) == []
    assert pedidos == []


def test_resposta_paginada_e_erro() -> None:
    fonte, _ = _fonte({"value": [_item()], "@odata.nextLink": "https://..."})
    with pytest.raises(ErroFonte, match="paginada"):
        fonte.expectativas_anuais(IPCA, INI, FIM)


def test_duplicata_igual_e_descartada_e_diferente_e_erro() -> None:
    fonte, _ = _fonte({"value": [_item(), _item()]})
    assert len(fonte.expectativas_anuais(IPCA, INI, FIM)) == 1
    fonte, _ = _fonte({"value": [_item(mediana=5.3), _item(mediana=5.4)]})
    with pytest.raises(ErroFonte, match="duas vezes"):
        fonte.expectativas_anuais(IPCA, INI, FIM)


@pytest.mark.parametrize(
    "item",
    [
        _item(mediana=None),
        _item(mediana="5.3"),  # texto: a API manda número; texto indicaria mudança de formato
        _item(ano="2027/2028"),
        {"Data": "2026-12-11"},
    ],
)
def test_item_invalido_e_erro(item: dict[str, Any]) -> None:
    fonte, _ = _fonte({"value": [item]})
    with pytest.raises(ErroFonte, match="item inválido"):
        fonte.expectativas_anuais(IPCA, INI, FIM)


def test_corpo_sem_value_e_erro() -> None:
    fonte, _ = _fonte([_item()])
    with pytest.raises(ErroFonte, match="'value'"):
        fonte.expectativas_anuais(IPCA, INI, FIM)
