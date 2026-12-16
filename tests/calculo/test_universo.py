"""Universo: small cap, ADTV com dia sem negócio = 0, tempo de listagem e setor da matriz."""

from datetime import date
from decimal import Decimal

import pytest

from trader_ai.calculo.universo import DadosTicker, Listagem, data_da_composicao, montar_universo
from trader_ai.config import CadastroAtivos, carregar_config
from trader_ai.interfaces import AtivoUniverso, CodigoNegociacao, EmpresaCadastro

UNIVERSO = carregar_config().universo  # large_mid R$ 20 mi, small_cap R$ 3 mi, 3 anos
CADASTRO = CadastroAtivos.model_validate(
    {
        "versao": 1,
        "setor_cvm": {"Petróleo e Gás": "Petroleo_Gas", "Bancos": "Bancos"},
        "setor_por_ticker": {
            "VBBR3": "Petroleo_Gas",
            "PETR3": {"setor": None, "motivo": "classe sem setor (teste)"},
        },
        "cnpj_por_ticker": {
            "CSNA3": {"cnpj": "33.042.730/0001-04", "evidencia": "x"},
            "MBRF3": {
                "cnpj": "03.853.896/0001-40",
                "evidencia": "x",
                "inicio_listagem": "2007-06-29",
            },
        },
    }
)
PETRO, BANCO, CSN = "33.000.167/0001-01", "60.872.504/0001-23", "33.042.730/0001-04"
CODIGOS = {
    t: CodigoNegociacao(t, c, "FCA " + t, date(1977, 7, 20), "fca")
    for t, c in [("PETR4", PETRO), ("PETR3", PETRO), ("ITSA4", BANCO), ("CSNA3", "errado")]
} | {  # FCA sem data de listagem; MBRF3 aqui é um código do FCA que o override ignora
    "NOVA3": CodigoNegociacao("NOVA3", BANCO, "NOVA", None, "fca"),
    "MBRF3": CodigoNegociacao("MBRF3", BANCO, "LIXO", date(1900, 1, 1), "fca"),
}
EMPRESAS = {
    PETRO: EmpresaCadastro(PETRO, "9512", "PETROBRAS", "Emp. Adm. Part. - Petróleo e Gás", "c"),
    BANCO: EmpresaCadastro(BANCO, "19348", "ITAUSA", "Intermediação Financeira", "c"),
    CSN: EmpresaCadastro(CSN, "4030", "CSN", "Metalurgia e Siderurgia", "c"),
}
BASE = date(2026, 12, 14)
INICIO_JANELA = date(2026, 9, 15)
MI = Decimal(1_000_000)


def _um(
    ticker: str = "PETR4",
    indices: frozenset[str] = frozenset({"IBOV"}),
    listado: date | None = date(2021, 1, 4),
    volumes: list[Decimal | None] | None = None,
    pregoes: int = 4,
    listagem: Listagem = "precos",
) -> AtivoUniverso:
    dados = DadosTicker(ticker, indices, listado, [21 * MI] * 4 if volumes is None else volumes)
    (ativo,) = montar_universo(
        [dados],
        codigos=CODIGOS,
        empresas=EMPRESAS,
        pregoes_janela=pregoes,
        inicio_janela=INICIO_JANELA,
        data_base=BASE,
        data_referencia=date(2026, 12, 16),
        universo=UNIVERSO,
        cadastro=CADASTRO,
        listagem=listagem,
        fonte="teste",
    )
    return ativo


def test_ativo_aprovado_com_setor_da_holding_e_classes_separadas() -> None:
    a = _um()
    assert a.aprovado and a.liquidez_media == Decimal("21000000.00")
    assert (a.cnpj, a.nome, a.setor) == (PETRO, "PETROBRAS", "Petroleo_Gas")  # prefixo removido
    assert not a.is_small_cap and a.data_referencia == date(2026, 12, 16)
    assert _um("PETR4").setor == "Petroleo_Gas"


def test_override_sem_setor_vence_o_setor_cvm() -> None:
    a = _um("PETR3")  # o setor CVM daria Petroleo_Gas
    assert (a.setor, a.motivo_sem_setor, a.cnpj) == (None, "classe sem setor (teste)", PETRO)
    assert a.aprovado


def test_dia_sem_negocio_conta_zero_no_adtv() -> None:
    # 21 mi em 3 de 4 pregões e um volume nulo: média 15,75 mi < 20 mi (large/mid)
    a = _um(volumes=[21 * MI, 21 * MI, 21 * MI, None], pregoes=4)
    assert a.liquidez_media == Decimal("15750000.00")
    assert a.motivo_exclusao == "liquidez: ADTV R$ 15,750,000 < R$ 20,000,000"
    assert _um(volumes=[21 * MI] * 3, pregoes=4).liquidez_media == Decimal("15750000.00")


def test_no_ibov_e_no_smll_e_small_cap_com_minimo_de_small() -> None:
    a = _um(indices=frozenset({"IBOV", "SMLL"}), volumes=[4 * MI] * 4)
    assert a.is_small_cap and a.aprovado  # 4 mi >= 3 mi
    assert not _um(indices=frozenset({"IBOV"}), volumes=[4 * MI] * 4).aprovado


def test_sem_preco_e_listagem_curta_acumulam_motivos() -> None:
    a = _um(volumes=[], listado=date(2024, 1, 2))
    assert a.liquidez_media is None
    assert a.motivo_exclusao == (
        "sem preço nos últimos 4 pregões; listagem: desde 2024-01-02 (< 3 anos)"
    )
    assert _um(listado=date(2023, 12, 14)).aprovado  # exatamente 3 anos antes da data base
    assert _um(listado=None).motivo_exclusao == "listagem: sem data de início"


def test_setor_override_cnpj_override_e_sem_setor() -> None:
    assert _um("VBBR3").setor == "Petroleo_Gas"  # por ticker, mesmo sem código no FCA
    csn = _um("CSNA3")
    assert (csn.cnpj, csn.setor) == (CSN, None)
    assert csn.motivo_sem_setor == "setor CVM sem mapeamento: Metalurgia e Siderurgia"
    assert _um("XPTO3").motivo_sem_setor == "sem CNPJ: ticker sem código válido no FCA"
    itsa = _um("ITSA4")
    assert itsa.setor is None and itsa.aprovado  # sem setor não exclui
    assert _um("ITSA4").nome == "ITAUSA"


def test_29_de_fevereiro_e_janela_vazia() -> None:
    base_bissexta = date(2028, 2, 29)
    (a,) = montar_universo(
        [DadosTicker("PETR4", frozenset({"IBOV"}), date(2025, 2, 28), [21 * MI])],
        codigos=CODIGOS,
        empresas=EMPRESAS,
        pregoes_janela=1,
        inicio_janela=base_bissexta,
        data_base=base_bissexta,
        data_referencia=base_bissexta,
        universo=UNIVERSO,
        cadastro=CADASTRO,
        listagem="precos",
        fonte="teste",
    )
    assert a.aprovado
    with pytest.raises(ValueError, match="sem pregões"):
        _um(pregoes=0)


@pytest.mark.parametrize(
    ("ticker", "primeiro_pregao", "esperado"),
    [
        ("PETR4", date(2025, 11, 10), date(1977, 7, 20)),  # FCA vence o 1º pregão (troca de código)
        ("NOVA3", date(2025, 11, 10), date(2025, 11, 10)),  # FCA sem data: 1º pregão
        ("XPTO3", date(2021, 1, 4), date(2021, 1, 4)),  # fora do FCA: 1º pregão
        ("MBRF3", date(2025, 9, 23), date(2007, 6, 29)),  # override vence; FCA (1900) ignorado
        ("CSNA3", date(2021, 1, 4), date(2021, 1, 4)),  # override sem data: 1º pregão, não FCA
    ],
)
def test_prioridade_da_listagem_no_modo_fca(
    ticker: str, primeiro_pregao: date, esperado: date
) -> None:
    assert _um(ticker, listado=primeiro_pregao, listagem="fca").listado_desde == esperado
    assert _um(ticker, listado=primeiro_pregao).listado_desde == primeiro_pregao  # modo precos


def test_data_da_composicao() -> None:
    d = date(2026, 12, 15)
    assert data_da_composicao({"IBOV": d, "SMLL": date(2026, 12, 8)}, ["IBOV", "SMLL"]) == d
    with pytest.raises(ValueError, match=r"sem composição de \['SMLL'\]"):
        data_da_composicao({"IBOV": d, "IDIV": d}, ["IBOV", "SMLL"])
    with pytest.raises(ValueError, match="datas distantes"):
        data_da_composicao({"IBOV": d, "SMLL": date(2026, 12, 7)}, ["IBOV", "SMLL"])


def test_troca_de_codigo_na_janela_alerta_sem_excluir() -> None:
    # PETR4 no FCA desde 1977, mas o código só aparece em precos_diarios dentro da janela
    a = _um(listado=date(2026, 11, 3), listagem="fca")
    assert a.aprovado and a.alerta == "troca de código na janela: ADTV subestimado"
    reprovado = _um(listado=date(2026, 11, 3), listagem="fca", volumes=[MI] * 4)
    assert reprovado.motivo_exclusao == (
        "liquidez: ADTV R$ 1,000,000 < R$ 20,000,000 (troca de código na janela: ADTV subestimado)"
    )
    assert _um(listado=date(2026, 9, 15), listagem="fca").alerta is None  # 1º pregão = início
    assert _um(listado=date(2026, 11, 3)).alerta is None  # modo precos: listagem = 1º pregão
    assert _um("NOVA3", listado=date(2026, 11, 3), listagem="fca").alerta is None  # sem FCA


def test_ticker_fora_dos_indices_e_excluido_com_a_data_nova() -> None:
    a = _um(indices=frozenset())
    assert not a.aprovado and not a.is_small_cap
    assert a.motivo_exclusao == "fora de IBOV/SMLL em 2026-12-16"
    assert (a.data_referencia, a.setor) == (date(2026, 12, 16), "Petroleo_Gas")
