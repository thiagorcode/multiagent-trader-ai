"""Adaptador SGS contra respostas no formato real da API (observado em dez/2026)."""

from datetime import date
from decimal import Decimal
from typing import Any

import httpx
import pytest

from trader_ai.coletor.bcb_sgs import FonteBcbSgs, _janelas
from trader_ai.coletor.http import ClienteHttp, PoliticaRetentativa
from trader_ai.interfaces import ErroFonte, FonteMacro, IndicadorMacro, IndicadorNaoSuportado

SEM_DADOS = {"erro": {"statusCode": 404, "detail": "SGSNegocioException: Value(s) not found"}}


def _fonte(responder: Any) -> tuple[FonteBcbSgs, list[httpx.Request]]:
    pedidos: list[httpx.Request] = []

    def manipulador(request: httpx.Request) -> httpx.Response:
        pedidos.append(request)
        status, corpo = responder(request)
        return httpx.Response(status, json=corpo)

    http = ClienteHttp(
        politica=PoliticaRetentativa(tentativas=1),
        transporte=httpx.MockTransport(manipulador),
        dormir=lambda _: None,
    )
    return FonteBcbSgs(http), pedidos


def test_satisfaz_a_porta() -> None:
    fonte: FonteMacro = _fonte(lambda _: (200, []))[0]  # mypy confere o Protocol aqui
    assert IndicadorMacro.SELIC_META in fonte.suporta()


def test_converte_datas_e_valores_exatos() -> None:
    fonte, pedidos = _fonte(
        lambda _: (
            200,
            [{"data": "08/12/2026", "valor": "13.75"}, {"data": "09/12/2026", "valor": "0.1"}],
        )
    )
    pontos = fonte.serie(IndicadorMacro.SELIC_META, date(2026, 12, 8), date(2026, 12, 9))
    assert [(p.data, p.valor) for p in pontos] == [
        (date(2026, 12, 8), Decimal("13.75")),
        (date(2026, 12, 9), Decimal("0.1")),  # Decimal exato: float daria 0.1000000000000000055...
    ]
    assert pontos[0].fonte == "bcb_sgs:432"
    assert pedidos[0].url.params["dataInicial"] == "08/12/2026"
    assert "bcdata.sgs.432" in str(pedidos[0].url)


def test_periodo_sem_dados_vira_lista_vazia() -> None:
    fonte, _ = _fonte(lambda _: (404, SEM_DADOS))
    assert fonte.serie(IndicadorMacro.IPCA_MENSAL, date(2026, 12, 1), date(2026, 12, 9)) == []


def test_outro_404_e_erro() -> None:
    fonte, _ = _fonte(lambda _: (404, {"erro": "série não existe"}))
    with pytest.raises(ErroFonte, match="404 inesperado"):
        fonte.serie(IndicadorMacro.IPCA_MENSAL, date(2026, 1, 1), date(2026, 2, 1))


def test_janelas_de_no_maximo_10_anos() -> None:
    janelas = _janelas(date(2010, 1, 1), date(2026, 12, 9))
    assert len(janelas) == 2
    assert janelas[0][0] == date(2010, 1, 1) and janelas[-1][1] == date(2026, 12, 9)
    for ini, fim in janelas:
        assert (fim - ini).days < 3653  # 10 anos
    # contíguas, sem buraco nem sobreposição
    assert (janelas[1][0] - janelas[0][1]).days == 1


def test_ponto_da_fronteira_entre_janelas_nao_duplica() -> None:
    """Regressão do bug achado na 1ª coleta real: em séries mensais a API inclui o mês que
    CONTÉM a data inicial, então o ponto da fronteira vinha nas duas janelas."""
    inicio, fim = date(2010, 1, 1), date(2026, 12, 9)
    fronteira = _janelas(inicio, fim)[1][0]  # início da 2ª janela, no meio de um mês
    mes = fronteira.replace(day=1)

    def responder(request: httpx.Request) -> tuple[int, Any]:
        ini = request.url.params["dataInicial"]
        # As duas janelas devolvem o ponto do dia 1 do mês da fronteira (como a API real).
        return 200, [{"data": mes.strftime("%d/%m/%Y"), "valor": "352886"}] if ini else []

    fonte, pedidos = _fonte(responder)
    pontos = fonte.serie(IndicadorMacro.CONCESSOES_CREDITO, inicio, fim)
    assert len(pedidos) == 2
    assert [p.data for p in pontos] == [mes]


def test_mesma_data_com_valores_diferentes_e_erro() -> None:
    fonte, _ = _fonte(
        lambda _: (
            200,
            [{"data": "01/11/2019", "valor": "1"}, {"data": "01/11/2019", "valor": "2"}],
        )
    )
    with pytest.raises(ErroFonte, match="valores diferentes"):
        fonte.serie(IndicadorMacro.IBC_BR, date(2019, 1, 1), date(2019, 12, 31))


@pytest.mark.parametrize(
    "item",
    [{"data": "2026-12-09", "valor": "1"}, {"data": "09/12/2026", "valor": "abc"}, {"valor": "1"}],
)
def test_item_malformado_falha_alto(item: dict[str, str]) -> None:
    fonte, _ = _fonte(lambda _: (200, [item]))
    with pytest.raises(ErroFonte, match="item inválido"):
        fonte.serie(IndicadorMacro.SELIC_META, date(2026, 12, 1), date(2026, 12, 31))


def test_indicador_que_o_sgs_nao_publica() -> None:
    fonte, pedidos = _fonte(lambda _: (200, []))
    with pytest.raises(IndicadorNaoSuportado):
        fonte.serie(IndicadorMacro.FED_FUNDS, date(2026, 1, 1), date(2026, 2, 1))
    assert pedidos == []
