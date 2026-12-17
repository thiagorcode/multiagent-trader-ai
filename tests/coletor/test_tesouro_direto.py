"""Taxas do Tesouro Direto: leitura do CSV (formato real, dez/2026) e coleta idempotente."""

from datetime import date
from decimal import Decimal

import httpx
import pytest
from sqlalchemy import text

from tests.banco.apoio import BancoTeste
from trader_ai.coletor.http import ClienteHttp, PoliticaRetentativa
from trader_ai.coletor.macro import coletar_macro
from trader_ai.coletor.tesouro_direto import INDICADOR, FonteTesouroDireto, ler_ntnb_longa
from trader_ai.interfaces import ErroFonte, FonteMacro, IndicadorMacro, IndicadorNaoSuportado

CABECALHO = (
    "Tipo Titulo;Data Vencimento;Data Base;Taxa Compra Manha;Taxa Venda Manha;"
    "PU Compra Manha;PU Venda Manha;PU Base Manha\n"
)
# 16/12: o mais longo é 15/05/2045; comparar o texto dd/mm/aaaa escolheria 15/08/2040 ("15/08" >
# "15/05"). O título com juros semestrais (mais longo) e o Selic não entram.
CSV = CABECALHO + (
    "Tesouro IPCA+;15/05/2045;16/12/2026;7,13;7,25;1359,52;1331,25;1331,25\n"
    "Tesouro IPCA+;15/08/2040;16/12/2026;7,19;7,31;1866,26;1837,14;1837,14\n"
    "Tesouro IPCA+ com Juros Semestrais;15/05/2060;16/12/2026;7,01;7,13;4000,00;3990,00;3990,00\n"
    "Tesouro Selic;01/03/2031;16/12/2026;0,11;0,12;20439,45;20420,40;20420,40\n"
    "Tesouro IPCA+;15/05/2029;16/12/2026;7,08;7,20;4072,26;4059,27;4059,27\n"
    "Tesouro IPCA+;15/05/2045;15/12/2026;7,15;7,27;1354,17;1326,02;1326,02\n"
    "Tesouro IPCA+;15/05/2019;14/05/2019;-0,94;-0,82;3224,89;3224,89;3224,38\n"
    # dia em que o mais longo veio sem taxa de compra: sem ponto, não cai para o 2º
    "Tesouro IPCA+;15/05/2045;12/12/2026;;7,27;1354,17;1326,02;1326,02\n"
    "Tesouro IPCA+;15/08/2040;12/12/2026;7,10;7,22;1866,26;1837,14;1837,14\n"
)


def test_mais_longo_por_dia_com_virgula_decimal() -> None:
    pontos = ler_ntnb_longa(CSV.encode())
    assert [(p.data, p.valor, p.fonte) for p in pontos] == [
        (date(2019, 5, 14), Decimal("-0.94"), "tesouro_direto:ipca+:2019-05-15"),
        (date(2026, 12, 15), Decimal("7.15"), "tesouro_direto:ipca+:2045-05-15"),
        (date(2026, 12, 16), Decimal("7.13"), "tesouro_direto:ipca+:2045-05-15"),
    ]
    assert {p.indicador for p in pontos} == {IndicadorMacro.NTNB_JURO_REAL_LONGO}


@pytest.mark.parametrize(
    "conteudo",
    [
        CSV + "Tesouro IPCA+;15/05/2045;32/12/2026;7,10;7,22;1;1;1\n",  # data inválida
        CSV + "Tesouro IPCA+;15/05/2045;11/12/2026;7.1.0;7,22;1;1;1\n",  # taxa inválida
        CSV + "Tesouro IPCA+;15/05/2045;11/12/2026\n",  # linha curta (truncada)
        CSV + "Tesouro IPCA+;15/05/2045;16/12/2026;7,14;7,25;1;1;1\n",  # mesma chave, outra taxa
        "Tipo Titulo;Data Base;Taxa Compra Manha\nTesouro IPCA+;16/12/2026;7,13\n",  # sem coluna
        CABECALHO + "Tesouro Selic;01/03/2031;16/12/2026;0,11;0,12;1;1;1\n",  # sem IPCA+
    ],
)
def test_formato_inesperado_e_erro_da_fonte(conteudo: str) -> None:
    with pytest.raises(ErroFonte):
        ler_ntnb_longa(conteudo.encode())


def test_linha_repetida_igual_e_descartada() -> None:
    linha = "Tesouro IPCA+;15/05/2045;16/12/2026;7,13;7,25;1359,52;1331,25;1331,25\n"
    assert ler_ntnb_longa((CSV + linha).encode()) == ler_ntnb_longa(CSV.encode())


def _fonte(csv: str) -> tuple[FonteTesouroDireto, list[httpx.Request]]:
    pedidos: list[httpx.Request] = []

    def manipulador(request: httpx.Request) -> httpx.Response:
        pedidos.append(request)
        return httpx.Response(200, content=csv.encode())

    http = ClienteHttp(
        politica=PoliticaRetentativa(tentativas=1),
        transporte=httpx.MockTransport(manipulador),
        dormir=lambda _: None,
    )
    return FonteTesouroDireto(http), pedidos


def test_satisfaz_a_porta_e_filtra_periodo() -> None:
    fonte: FonteMacro = _fonte(CSV)[0]  # mypy confere o Protocol aqui
    assert fonte.suporta() == {INDICADOR}
    pontos = fonte.serie(INDICADOR, date(2026, 12, 16), date(2026, 12, 31))
    assert [p.data for p in pontos] == [date(2026, 12, 16)]
    with pytest.raises(IndicadorNaoSuportado):
        fonte.serie(IndicadorMacro.SELIC_META, date(2026, 1, 1), date(2026, 12, 31))


def test_coleta_idempotente_no_banco(banco: BancoTeste) -> None:
    app = banco.engine("app")
    fonte, pedidos = _fonte(CSV)

    def coletar() -> tuple[int, int, int]:
        (r,) = coletar_macro(
            fonte, "tesouro_direto", app, [INDICADOR], date(2010, 1, 1), date(2026, 12, 17)
        )
        assert r.resultado is not None
        return r.resultado.recebidas, r.resultado.novas, r.resultado.alteradas

    assert coletar() == (3, 3, 0)
    # 2ª rodada: incremental (a partir de 16/12 - 90 dias) e nada novo nem alterado
    assert coletar() == (2, 0, 0)
    assert len(pedidos) == 2
    with app.connect() as c:
        linhas = c.execute(
            text("SELECT data, valor FROM series_macro WHERE indicador = :i ORDER BY data"),
            {"i": INDICADOR.value},
        ).all()
        sucesso = c.execute(
            text("SELECT count(*) FROM coletas WHERE fonte = 'tesouro_direto' AND status='sucesso'")
        ).scalar_one()
    assert [(d, Decimal(v)) for d, v in linhas] == [
        (date(2019, 5, 14), Decimal("-0.94")),
        (date(2026, 12, 15), Decimal("7.15")),
        (date(2026, 12, 16), Decimal("7.13")),
    ]
    assert sucesso == 2


def test_bytes_que_nao_sao_utf8_viram_erro_da_fonte() -> None:
    # sem isso o UnicodeDecodeError escapa do executar_coleta e derruba o job diário
    with pytest.raises(ErroFonte):
        ler_ntnb_longa(
            b"\xff\xfe" + CSV.encode("latin-1") + "Tesouro IPCA+ Ação;é\n".encode("latin-1")
        )
