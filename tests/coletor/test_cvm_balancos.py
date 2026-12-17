"""Leitor dos demonstrativos da CVM contra ZIPs no formato real (dfp/itr_cia_aberta, dez/2026)."""

import io
import zipfile
from datetime import date
from decimal import Decimal

import httpx
import pytest

from trader_ai.coletor.cvm_balancos import (
    DEMONSTRATIVOS,
    FonteCvmBalancos,
    ler_composicao,
    ler_zip,
)
from trader_ai.coletor.http import ClienteHttp, PoliticaRetentativa
from trader_ai.interfaces import ComposicaoCapital, ErroFonte, FonteBalancos, LinhaDemonstrativo

PETRO = "33.000.167/0001-01"
FECHADA = "11.111.111/0001-11"  # só publica individual
CAB_DRE = (
    "CNPJ_CIA;DT_REFER;VERSAO;DENOM_CIA;CD_CVM;GRUPO_DFP;MOEDA;ESCALA_MOEDA;ORDEM_EXERC;"
    "DT_INI_EXERC;DT_FIM_EXERC;CD_CONTA;DS_CONTA;VL_CONTA;ST_CONTA_FIXA"
)
CAB_BP = (
    "CNPJ_CIA;DT_REFER;VERSAO;DENOM_CIA;CD_CVM;GRUPO_DFP;MOEDA;ESCALA_MOEDA;ORDEM_EXERC;"
    "DT_FIM_EXERC;CD_CONTA;DS_CONTA;VL_CONTA;ST_CONTA_FIXA"
)


def _dre(
    cnpj: str,
    conta: str,
    valor: str,
    *,
    ini: str = "2025-01-01",
    ref: str = "2025-12-31",
    ordem: str = "ÚLTIMO",
    escala: str = "MIL",
    moeda: str = "REAL",
) -> str:
    return (
        f"{cnpj};{ref};1;EMPRESA;009512;DF - DRE;{moeda};{escala};{ordem};{ini};{ref};"
        f"{conta};Receita de Venda;{valor};S"
    )


def _bp(cnpj: str, conta: str, valor: str, ref: str = "2025-12-31") -> str:
    return (
        f"{cnpj};{ref};1;EMPRESA;009512;DF - BP;REAL;MIL;ÚLTIMO;{ref};{conta};Ativo Total;{valor};S"
    )


CAB_CAPITAL = (
    "CNPJ_CIA;DT_REFER;VERSAO;DENOM_CIA;QT_ACAO_ORDIN_CAP_INTEGR;QT_ACAO_PREF_CAP_INTEGR;"
    "QT_ACAO_TOTAL_CAP_INTEGR;QT_ACAO_ORDIN_TESOURO;QT_ACAO_PREF_TESOURO;QT_ACAO_TOTAL_TESOURO"
)


def _zip(
    doc: str = "dfp",
    ano: int = 2025,
    pular: str = "",
    capital: list[str] | None = None,
    **conteudo: list[str],
) -> bytes:
    """`conteudo` por arquivo: DRE_con=[linhas...]. Arquivos não citados vão só com o cabeçalho.
    `capital`: linhas da composição do capital (None = arquivo ausente)."""
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as z:
        if capital is not None:
            texto = "\r\n".join([CAB_CAPITAL, *capital]) + "\r\n"
            z.writestr(f"{doc}_cia_aberta_composicao_capital_{ano}.csv", texto.encode("latin-1"))
        for dem in DEMONSTRATIVOS:
            for suf in ("con", "ind"):
                if f"{dem}_{suf}" == pular:
                    continue
                cab = CAB_BP if dem.startswith("BP") else CAB_DRE
                texto = "\r\n".join([cab, *conteudo.get(f"{dem}_{suf}", [])]) + "\r\n"
                z.writestr(f"{doc}_cia_aberta_{dem}_{suf}_{ano}.csv", texto.encode("latin-1"))
    return buffer.getvalue()


def _resumo(linhas: list[LinhaDemonstrativo]) -> list[tuple[str, str, str, bool, date, Decimal]]:
    return sorted(
        (x.cnpj, x.demonstrativo, x.conta, x.consolidado, x.inicio, x.valor) for x in linhas
    )


def test_converte_escala_e_descarta_o_ano_anterior() -> None:
    r = ler_zip(
        "dfp",
        2025,
        _zip(
            DRE_con=[
                _dre(PETRO, "3.01", "497549000.0000000000"),
                _dre(
                    PETRO,
                    "3.01",
                    "490829000.0000000000",
                    ini="2024-01-01",
                    ref="2024-12-31",
                    ordem="PENÚLTIMO",
                ),
                _dre(PETRO, "3.11", "-12.5000000000", escala="UNIDADE"),
            ],
            BPA_con=[_bp(PETRO, "1", "1000.0000000000")],
        ),
    )
    assert _resumo(r) == [
        (PETRO, "BPA", "1", True, date(2025, 12, 31), Decimal("1000000")),  # balanço: inicio = ref
        (PETRO, "DRE", "3.01", True, date(2025, 1, 1), Decimal("497549000000")),
        (PETRO, "DRE", "3.11", True, date(2025, 1, 1), Decimal("-12.5")),
    ]
    assert r[0].cd_cvm == "009512" and r[0].versao == 1 and r[0].fonte == "cvm:dfp_2025"


def test_individual_so_para_quem_nao_tem_consolidado() -> None:
    r = ler_zip(
        "dfp",
        2025,
        _zip(
            DRE_con=[_dre(PETRO, "3.01", "10")],
            DRE_ind=[_dre(PETRO, "3.01", "7"), _dre(FECHADA, "3.01", "3")],
        ),
    )
    assert [(x.cnpj, x.consolidado, x.valor) for x in r] == [
        (PETRO, True, Decimal(10000)),
        (FECHADA, False, Decimal(3000)),
    ]


def test_itr_guarda_trimestre_e_acumulado() -> None:
    r = ler_zip(
        "itr",
        2026,
        _zip(
            "itr",
            2026,
            DRE_con=[
                _dre(PETRO, "3.01", "100", ini="2026-07-01", ref="2026-09-30"),
                _dre(PETRO, "3.01", "300", ini="2026-01-01", ref="2026-09-30"),
            ],
        ),
    )
    assert [(x.inicio, x.valor) for x in r] == [
        (date(2026, 7, 1), Decimal(100000)),
        (date(2026, 1, 1), Decimal(300000)),
    ]


def test_duplicata_identica_some_e_conflitante_tira_so_o_documento() -> None:
    r = ler_zip(
        "dfp",
        2025,
        _zip(
            DRE_con=[
                _dre(PETRO, "3.01", "10"),
                _dre(PETRO, "3.01", "10"),  # idêntica: fica uma
                _dre(FECHADA, "3.01", "1"),
                _dre(FECHADA, "3.01", "2"),
                _dre(FECHADA, "3.02", "5"),
            ]
        ),
    )
    assert [(x.cnpj, x.conta) for x in r] == [(PETRO, "3.01")]


@pytest.mark.parametrize(
    ("zip_", "erro"),
    [
        (_zip(pular="DVA_ind"), "falta dfp_cia_aberta_DVA_ind_2025.csv"),
        (_zip(DRE_con=[_dre(PETRO, "3.01", "abc")]), "DRE_con_2025.csv, linha 2: inválida"),
        (_zip(DRE_con=[_dre(PETRO, "3.01", "1", escala="BILHAO")]), "linha 2: inválida"),
        (_zip(DRE_con=[_dre(PETRO, "3.01", "1", moeda="DOLAR")]), "moeda DOLAR"),
        (b"isto nao e um zip", "arquivo inválido"),
    ],
)
def test_arquivo_ruim_e_erro_da_fonte(zip_: bytes, erro: str) -> None:
    with pytest.raises(ErroFonte, match=erro):
        ler_zip("dfp", 2025, zip_)


def test_coluna_ausente_e_erro() -> None:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as z:
        for dem in DEMONSTRATIVOS:
            for suf in ("con", "ind"):
                z.writestr(f"dfp_cia_aberta_{dem}_{suf}_2025.csv", "CNPJ_CIA;DT_REFER\r\n")
    with pytest.raises(ErroFonte, match="colunas ausentes"):
        ler_zip("dfp", 2025, buffer.getvalue())


def test_fonte_baixa_o_arquivo_certo() -> None:
    pedidos: list[str] = []

    def manipulador(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        pedidos.append(url)
        doc, ano = ("itr" if "/ITR/" in url else "dfp"), int(url[-8:-4])
        return httpx.Response(200, content=_zip(doc, ano, DRE_con=[_dre(PETRO, "3.01", "1")]))

    http = ClienteHttp(
        politica=PoliticaRetentativa(tentativas=1),
        transporte=httpx.MockTransport(manipulador),
        dormir=lambda _: None,
    )
    fonte: FonteBalancos = FonteCvmBalancos(http)
    assert len(fonte.demonstrativos(2026, trimestral=True)) == 1
    assert pedidos == [
        "https://dados.cvm.gov.br/dados/CIA_ABERTA/DOC/ITR/DADOS/itr_cia_aberta_2026.zip"
    ]
    with pytest.raises(ErroFonte, match=r"falta itr_cia_aberta_composicao_capital_2026\.csv"):
        fonte.composicao_capital(2026, trimestral=True)
    assert len(pedidos) == 1  # a composição usa o ZIP já baixado
    fonte.demonstrativos(2025, trimestral=False)
    fonte.demonstrativos(2025, trimestral=False)
    assert len(pedidos) == 2


def test_csv_com_campo_gigante_e_erro_da_fonte() -> None:
    """Regressão (code review): csv.Error não é ValueError e escapava do isolamento por ano.
    Campo acima de csv.field_size_limit() (128 KB) levanta csv.Error."""
    with pytest.raises(ErroFonte, match="arquivo inválido"):
        ler_zip("dfp", 2025, _zip(DRE_con=[_dre(PETRO, "3.01", "1" * 200_000)]))


# Linhas reais do DFP 2025 (sem unidade: Petrobras em ações, Itaú em milhares de ações)
PETRO_CAPITAL = f"{PETRO};2025-12-31;1;PETROBRAS;7442231382;5446501379;12888732761;0;0;0"
ITAU_CAPITAL = "60.872.504/0001-23;2025-12-31;2;ITAU;5617743;5409126;11026869;0;345;345"
VOTORANTIM = "59.588.111/0001-03;2025-12-31;1;BV;2193305693;1201904359;3395210052;0;0;0"


def test_composicao_do_capital_como_publicada() -> None:
    r = ler_composicao(
        "dfp", 2025, _zip(capital=[PETRO_CAPITAL, ITAU_CAPITAL, VOTORANTIM, VOTORANTIM])
    )
    assert len(r) == 3  # duplicata idêntica (Votorantim, real) some
    itau = next(x for x in r if x.cnpj.startswith("60.872"))
    assert itau == ComposicaoCapital(
        "60.872.504/0001-23",
        date(2025, 12, 31),
        2,
        5617743,
        5409126,
        11026869,
        0,
        345,
        345,
        "cvm:dfp_2025",
    )
    assert itau.em_circulacao == 11026524
    petro = next(x for x in r if x.cnpj == PETRO)
    assert petro.em_circulacao == 12888732761


def test_composicao_conflitante_ou_negativa_tira_so_o_documento() -> None:
    outra = VOTORANTIM.replace("3395210052;0;0;0", "3395210052;1;0;1")
    # Bradesco, DFP 2022 (real): tesouraria publicada negativa
    bradesco = (
        "60.746.948/0001-12;2025-12-31;1;BRADESCO;5338394;5320094;10658488;-8089;-8229;-16318"
    )
    r = ler_composicao(
        "itr", 2025, _zip("itr", capital=[PETRO_CAPITAL, VOTORANTIM, outra, bradesco])
    )
    assert [x.cnpj for x in r] == [PETRO]


def test_composicao_fora_do_formato_e_erro_da_fonte() -> None:
    with pytest.raises(ErroFonte, match="linha 2: inválida"):
        ler_composicao("dfp", 2025, _zip(capital=[PETRO_CAPITAL.replace("12888732761", "1,2")]))


def test_composicao_sem_coluna_e_erro() -> None:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as z:
        z.writestr("dfp_cia_aberta_composicao_capital_2025.csv", "CNPJ_CIA;DT_REFER;VERSAO\r\n")
    with pytest.raises(ErroFonte, match="colunas ausentes"):
        ler_composicao("dfp", 2025, buffer.getvalue())


@pytest.mark.parametrize(
    ("total", "tesouraria", "circulacao"), [(0, 0, None), (10, 11, None), (10, 3, 7)]
)
def test_em_circulacao(total: int, tesouraria: int, circulacao: int | None) -> None:
    x = ComposicaoCapital(
        "x", date(2025, 12, 31), 1, total, 0, total, tesouraria, 0, tesouraria, "f"
    )
    assert x.em_circulacao == circulacao


def test_composicao_com_duas_versoes_fica_a_maior() -> None:
    # Inter & Co, DFP 2021 (real): v1 e v2 do mesmo documento no arquivo
    inter = "42.737.954/0001-21;2021-12-31;{v};INTER;228521790;37718654;266240444;0;0;{t}"
    r = ler_composicao(
        "dfp", 2021, _zip(ano=2021, capital=[inter.format(v=1, t=0), inter.format(v=2, t=5)])
    )
    assert [(x.versao, x.tesouraria_total) for x in r] == [(2, 5)]
    # versão antiga negativa não importa; a mais nova negativa tira o documento
    assert (
        len(
            ler_composicao(
                "dfp",
                2021,
                _zip(ano=2021, capital=[inter.format(v=1, t=-1), inter.format(v=2, t=0)]),
            )
        )
        == 1
    )
    assert (
        ler_composicao(
            "dfp", 2021, _zip(ano=2021, capital=[inter.format(v=1, t=0), inter.format(v=2, t=-1)])
        )
        == []
    )
