"""Leitor do COTAHIST (B3) contra o layout de largura fixa real (conferido em dez/2026)."""

import io
import zipfile
from datetime import date
from decimal import Decimal

import httpx
import pytest

from trader_ai.coletor.b3_cotahist import FonteB3Cotahist, ler_cotahist
from trader_ai.coletor.http import ClienteHttp, PoliticaRetentativa
from trader_ai.interfaces import Cotacao, ErroFonte, FontePrecos

# Linha real do arquivo COTAHIST_D11122026 (PETR4 em 11/12/2026), sem alteração.
PETR4_REAL = (
    "012026121102PETR4       010PETROBRAS   PN  ED  N2   R$  000000000406200000000040"
    "64000000000395700000000039920000000003979000000000397800000000039805668700000000"
    "0085894900000000342922449000000000000000009999123100000010000000000000BRPETRACNP"
    "R6231"
)


def _linha(
    ticker: str,
    dia: str = "20261211",
    codbdi: str = "02",
    tpmerc: str = "010",
    ultimo: int = 1000,  # centavos
    volume: int = 500000,  # centavos
    fator: int = 1,
    especi: str = "ON",
) -> str:
    """Monta uma linha 01 no layout da B3 (só os campos que o leitor usa têm valor)."""
    preco = f"{ultimo:013d}"
    linha = (
        f"01{dia}{codbdi}{ticker:<12}{tpmerc}{'NOME':<12}{especi:<10}{'':3}{'R$':<4}"
        + preco * 5  # abertura, máxima, mínima, média, último
        + "0" * 26  # melhores ofertas de compra e venda
        + "00001"  # número de negócios
        + "0" * 18  # quantidade
        + f"{volume:018d}"
        + "0" * 13  # preço de exercício
        + "0"  # indicador de correção
        + "99991231"  # vencimento
        + f"{fator:07d}"
        + "0" * 13  # pontos
        + f"{'BR0000000000':<12}"
        + "000"
    )
    assert len(linha) == 245
    return linha


def _arquivo(*linhas: str, total: int | None = None) -> str:
    total = len(linhas) if total is None else total
    return "\r\n".join(
        [
            f"{'00COTAHIST.2026BOVESPA 20261211':<245}",
            *linhas,
            f"{f'99COTAHIST.2026BOVESPA 20261211{total:011d}':<245}",  # total nas pos. 32-42
        ]
    )


def _ler(texto: str) -> list[Cotacao]:
    return ler_cotahist(texto.splitlines())


def test_linha_real_da_petr4() -> None:
    assert len(PETR4_REAL) == 245
    (c,) = _ler(_arquivo(PETR4_REAL))
    assert (c.ticker, c.data) == ("PETR4", date(2026, 12, 11))
    assert c.fechamento == Decimal("39.79")
    assert (c.abertura, c.maxima, c.minima) == (
        Decimal("40.62"),
        Decimal("40.64"),
        Decimal("39.57"),
    )
    # 85,9 milhões de ações x ~R$ 39,9 = R$ 3,43 bi: confere com a quantidade da mesma linha.
    assert c.volume_financeiro == Decimal("3429224490.00")
    assert c.fonte == "b3_cotahist"


def test_fator_de_cotacao_divide_o_preco() -> None:
    (c,) = _ler(_arquivo(_linha("XPTO3", ultimo=165624, fator=100)))
    assert c.fechamento == Decimal("16.5624")  # R$ 1.656,24 por lote de 100 ações


def test_filtra_so_acoes_a_vista() -> None:
    texto = _arquivo(
        _linha("ACAO3"),
        _linha("ACAO4", especi="PNA N1"),
        _linha("UNIT11", especi="UNT N2"),
        _linha("RJUD3", codbdi="08"),  # recuperação judicial: continua sendo ação
        _linha("AAPL34", especi="DRN"),  # BDR com CODBDI 02, como vinha até 2022
        _linha("IBOV11", especi="IBO", fator=100),
        _linha("FUND11", codbdi="12"),  # FII
        _linha("ETF11", codbdi="14"),  # ETF
        _linha("ACAO3F", codbdi="96", tpmerc="020"),  # fracionário
        _linha("OPCAO", codbdi="78", tpmerc="070"),  # opção
    )
    assert sorted(c.ticker for c in _ler(texto)) == ["ACAO3", "ACAO4", "RJUD3", "UNIT11"]


def test_arquivo_truncado_e_erro() -> None:
    with pytest.raises(ErroFonte, match="trailer diz 3"):
        _ler(_arquivo(_linha("A3"), _linha("B3"), total=3))
    with pytest.raises(ErroFonte, match="trailer 99 ausente"):
        _ler(_arquivo(_linha("A3")).rsplit("\r\n", 1)[0])


def test_trailer_dos_anuais_antigos_conta_cabecalho_e_trailer() -> None:
    """Regressão: COTAHIST_A2021..A2024 reais trazem total = registros + 2 (visto em dez/2026)."""
    assert len(_ler(_arquivo(_linha("A3"), _linha("B3"), total=4))) == 2


def test_sem_cabecalho_e_erro() -> None:
    with pytest.raises(ErroFonte, match="cabeçalho"):
        _ler("lixo")


def test_linha_malformada_e_erro() -> None:
    quebrada = _linha("A3")[:108] + "abc" + _linha("A3")[111:]
    with pytest.raises(ErroFonte, match="linha inválida"):
        _ler(_arquivo(quebrada))


def test_duplicata_diferente_e_erro() -> None:
    with pytest.raises(ErroFonte, match="duas vezes"):
        _ler(_arquivo(_linha("A3", ultimo=100), _linha("A3", ultimo=200)))


def _fonte(conteudos: dict[str, bytes]) -> tuple[FonteB3Cotahist, list[str]]:
    pedidos: list[str] = []

    def manipulador(request: httpx.Request) -> httpx.Response:
        pedidos.append(str(request.url))
        nome = request.url.path.rsplit("/", 1)[1]
        return (
            httpx.Response(200, content=conteudos[nome])
            if nome in conteudos
            else httpx.Response(404)
        )

    http = ClienteHttp(
        politica=PoliticaRetentativa(tentativas=1),
        transporte=httpx.MockTransport(manipulador),
        dormir=lambda _: None,
    )
    return FonteB3Cotahist(http), pedidos


def _zip(texto: str) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as z:
        z.writestr("COTAHIST_A2026.TXT", texto.encode("latin-1"), zipfile.ZIP_DEFLATED)
    return buffer.getvalue()


def test_fonte_baixa_um_arquivo_por_ano_e_filtra_o_periodo() -> None:
    fonte: FontePrecos
    fonte, pedidos = _fonte(
        {
            "COTAHIST_A2025.ZIP": _zip(_arquivo(_linha("A3", dia="20251230"))),
            "COTAHIST_A2026.ZIP": _zip(
                _arquivo(_linha("A3", dia="20260102"), _linha("A3", dia="20260301"))
            ),
        }
    )
    r = fonte.cotacoes(date(2025, 12, 1), date(2026, 1, 31))
    assert [c.data for c in r] == [date(2025, 12, 30), date(2026, 1, 2)]
    assert [p.rsplit("/", 1)[1] for p in pedidos] == ["COTAHIST_A2025.ZIP", "COTAHIST_A2026.ZIP"]


def test_zip_invalido_e_erro() -> None:
    fonte, _ = _fonte({"COTAHIST_A2026.ZIP": b"<html>manutencao</html>"})
    with pytest.raises(ErroFonte, match="ZIP inválido"):
        fonte.cotacoes(date(2026, 1, 1), date(2026, 3, 31))


def test_zip_com_dados_corrompidos_e_erro_da_fonte() -> None:
    """Regressão (code review): zlib.error/EOFError não podem escapar como exceção genérica."""
    conteudo = bytearray(_zip(_arquivo(*[_linha(f"A{i}3") for i in range(50)])))
    inicio_dados = conteudo.index(b"COTAHIST_A2026.TXT") + len("COTAHIST_A2026.TXT")
    conteudo[inicio_dados + 10 : inicio_dados + 60] = b"\xff" * 50  # estraga o fluxo deflate
    fonte, _ = _fonte({"COTAHIST_A2026.ZIP": bytes(conteudo)})
    with pytest.raises(ErroFonte, match="ZIP inválido"):
        fonte.cotacoes(date(2026, 1, 1), date(2026, 3, 31))


def test_periodo_curto_usa_os_diarios_e_404_e_dia_sem_pregao() -> None:
    """Job diário de 07/12 (seg) a 16/12/2026 (qua, hoje): 404 = sem pregão ou ainda não saiu."""
    fonte, pedidos = _fonte(
        {
            "COTAHIST_D07122026.ZIP": _zip(_arquivo(_linha("A3", dia="20261207"))),
            "COTAHIST_D15122026.ZIP": _zip(_arquivo(_linha("A3", dia="20261215"))),
        }
    )
    r = fonte.cotacoes(date(2026, 12, 7), date(2026, 12, 16))
    assert [c.data for c in r] == [date(2026, 12, 7), date(2026, 12, 15)]
    # só dias úteis (sem 12 e 13/12); os outros deram 404 = sem dado
    assert [p.rsplit("_D", 1)[1][:4] for p in pedidos] == [
        "0712", "0812", "0912", "1012", "1112", "1412", "1512", "1612"
    ]  # fmt: skip


def test_virada_do_ano_fecha_o_ano_anterior_pelo_anual() -> None:
    """Regressão (code review): um diário em 404 no fim do ano não pode virar "ano completo"."""
    fonte, pedidos = _fonte(
        {
            "COTAHIST_A2025.ZIP": _zip(
                _arquivo(_linha("A3", dia="20251229"), _linha("A3", dia="20251230"))
            ),
            "COTAHIST_D02012026.ZIP": _zip(_arquivo(_linha("A3", dia="20260102"))),
        }
    )
    r = fonte.cotacoes(date(2025, 12, 29), date(2026, 1, 5))
    assert [c.data for c in r] == [date(2025, 12, 29), date(2025, 12, 30), date(2026, 1, 2)]
    assert [p.rsplit("/", 1)[1] for p in pedidos] == [
        "COTAHIST_A2025.ZIP", "COTAHIST_D01012026.ZIP", "COTAHIST_D02012026.ZIP",
        "COTAHIST_D05012026.ZIP",
    ]  # fmt: skip


def test_rodada_em_31_12_usa_o_anual_mesmo_com_o_diario_de_30_12_em_404() -> None:
    fonte, pedidos = _fonte({"COTAHIST_A2025.ZIP": _zip(_arquivo(_linha("A3", dia="20251230")))})
    r = fonte.cotacoes(date(2025, 12, 23), date(2025, 12, 31))
    assert [c.data for c in r] == [date(2025, 12, 30)]
    assert [p.rsplit("/", 1)[1] for p in pedidos] == ["COTAHIST_A2025.ZIP"]


def test_janela_toda_em_404_e_erro() -> None:
    """8 dias (6 úteis) sem nenhum arquivo: URL mudou ou fonte fora, não é feriado."""
    fonte, _ = _fonte({})
    with pytest.raises(ErroFonte, match="nenhum arquivo"):
        fonte.cotacoes(date(2026, 12, 8), date(2026, 12, 15))


def test_feriado_seguido_do_dia_ainda_nao_publicado_nao_e_erro() -> None:
    """Natal (24 e 25/12/2026, qui e sex) + hoje (28/12, ainda sem arquivo): 2 dias úteis em 404."""
    fonte, _ = _fonte({})
    assert fonte.cotacoes(date(2026, 12, 24), date(2026, 12, 28)) == []


def test_diario_com_cotacao_de_outro_dia_e_erro() -> None:
    fonte, _ = _fonte({"COTAHIST_D02012026.ZIP": _zip(_arquivo(_linha("A3", dia="20260105")))})
    with pytest.raises(ErroFonte, match="outro dia"):
        fonte.cotacoes(date(2026, 1, 2), date(2026, 1, 2))


def test_diario_com_zip_invalido_e_erro() -> None:
    fonte, _ = _fonte({"COTAHIST_D02012026.ZIP": b"<html>manutencao</html>"})
    with pytest.raises(ErroFonte, match="02/01/2026: ZIP inválido"):
        fonte.cotacoes(date(2026, 1, 2), date(2026, 1, 2))
