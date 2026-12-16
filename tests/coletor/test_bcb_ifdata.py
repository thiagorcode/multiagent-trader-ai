"""Adaptador do IF.data contra respostas no formato real da API Olinda (observado em dez/2026)."""

from datetime import date
from decimal import Decimal
from typing import Any
from urllib.parse import unquote

import httpx
import pytest

from trader_ai.coletor.bcb_ifdata import FonteBcbIfData
from trader_ai.coletor.http import ClienteHttp, PoliticaRetentativa
from trader_ai.interfaces import ErroFonte, FontePrudencial, MetricaPrudencial

FIM = date(2025, 6, 30)
NOMES = {
    "79664": "Índice de Basileia \n(n) = (e) / (j)",
    "79659": "Índice de Capital Principal \n(l) = (a) / (j)",
    "148834": "Inadimplência",
    "24454": "Total Geral",
}


def _item(conta: str, saldo: Any, cod: str = "C0080099", ano_mes: str = "202506") -> dict[str, Any]:
    return {
        "CodInst": cod,
        "AnoMes": ano_mes,
        "Conta": conta,
        "NomeColuna": NOMES[conta],
        "Saldo": saldo,
    }


CAPITAL = [_item("79664", 0.16531858996047), _item("79659", 0.131158517223507)]
CARTEIRA = [_item("148834", 24568725215.41), _item("24454", 1112292717487.32)]


def _fonte(
    por_relatorio: dict[str, Any],
) -> tuple[FonteBcbIfData, list[str]]:
    urls: list[str] = []

    def manipulador(request: httpx.Request) -> httpx.Response:
        url = unquote(str(request.url))
        urls.append(url)
        relatorio = url.split("@Relatorio='")[1].split("'")[0]
        return httpx.Response(200, json=por_relatorio[relatorio])

    http = ClienteHttp(
        politica=PoliticaRetentativa(tentativas=1),
        transporte=httpx.MockTransport(manipulador),
        dormir=lambda _: None,
    )
    return FonteBcbIfData(http), urls


def test_satisfaz_a_porta_e_trimestre_nao_publicado_e_vazio() -> None:
    fonte: FontePrudencial = _fonte({"5": {"value": []}})[0]  # mypy confere o Protocol aqui
    assert fonte.indicadores(FIM) == []


def test_converte_as_quatro_metricas_em_decimal_exato() -> None:
    fonte, urls = _fonte({"5": {"value": CAPITAL}, "16": {"value": CARTEIRA}})
    r = {x.metrica: x for x in fonte.indicadores(FIM)}
    assert r[MetricaPrudencial.INDICE_BASILEIA].valor == Decimal("0.16531858996047")
    assert r[MetricaPrudencial.INDICE_CAPITAL_PRINCIPAL].valor == Decimal("0.131158517223507")
    assert r[MetricaPrudencial.CARTEIRA_INADIMPLIDA].valor == Decimal("24568725215.41")
    assert r[MetricaPrudencial.CARTEIRA_CREDITO].fonte == "bcb_ifdata:16"
    assert {(x.cod_inst, x.data) for x in r.values()} == {("C0080099", FIM)}
    assert "@AnoMes=202506&@TipoInstituicao=1&@Relatorio='5'" in urls[0]
    assert "Conta eq '79664' or Conta eq '79659'" in urls[0]


def test_antes_da_4966_so_tem_capital() -> None:
    capital = [_item(c, 0.16, ano_mes="202412") for c in ("79664", "79659")]
    fonte, _ = _fonte({"5": {"value": capital}, "16": {"value": []}})
    assert len(fonte.indicadores(date(2024, 12, 31))) == 2


def test_depois_da_4966_carteira_vazia_e_erro() -> None:
    fonte, _ = _fonte({"5": {"value": CAPITAL}, "16": {"value": []}})
    with pytest.raises(ErroFonte, match="carteira vazia"):
        fonte.indicadores(FIM)


def test_saldo_nulo_e_pulado_nunca_vira_zero() -> None:
    nulo = _item("79664", None, cod="00068987")
    fonte, _ = _fonte({"5": {"value": [*CAPITAL, nulo]}, "16": {"value": CARTEIRA}})
    assert {x.cod_inst for x in fonte.indicadores(FIM)} == {"C0080099"}


@pytest.mark.parametrize(
    "capital",
    [
        [_item("79664", 0.16)],  # conta de capital principal sumiu: leiaute mudou
        [{**CAPITAL[0], "NomeColuna": "Razão de Alavancagem"}, CAPITAL[1]],  # código reaproveitado
        [_item("79664", "0.16"), CAPITAL[1]],  # número como texto
        [_item("79664", 0.16, ano_mes="202503"), CAPITAL[1]],  # outro trimestre
        [_item("79664", 0.16), _item("79664", 0.17), CAPITAL[1]],  # contraditório
        [None, *CAPITAL],  # item que não é objeto
        [{**CAPITAL[0], "Conta": ["x"]}, CAPITAL[1]],  # Conta que não é texto
    ],
)
def test_resposta_estranha_falha_alto(capital: list[dict[str, Any]]) -> None:
    fonte, _ = _fonte({"5": {"value": capital}, "16": {"value": CARTEIRA}})
    with pytest.raises(ErroFonte):
        fonte.indicadores(FIM)


def test_resposta_paginada_e_erro() -> None:
    fonte, _ = _fonte({"5": {"value": CAPITAL, "@odata.nextLink": "x"}})
    with pytest.raises(ErroFonte, match="paginada"):
        fonte.indicadores(FIM)


def test_data_fora_do_fim_de_trimestre_e_bug_de_quem_chama() -> None:
    fonte, _ = _fonte({})
    with pytest.raises(ValueError):
        fonte.indicadores(date(2025, 6, 29))
