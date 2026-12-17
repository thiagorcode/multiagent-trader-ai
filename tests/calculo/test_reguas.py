"""Parser das faixas: bordas, formas aceitas, erros e todas as réguas do YAML real."""

from decimal import Decimal
from pathlib import Path

import pytest

from trader_ai.calculo.reguas import Faixa, faixa_do_valor, interpretar_faixas, validar_reguas
from trader_ai.config.carregar import ARQUIVO_RUBRICAS, carregar_config, carregar_rubricas
from trader_ai.config.rubricas import Faixas

D = Decimal


def _rotulo(faixas: Faixas, valor: str) -> str:
    return faixa_do_valor(interpretar_faixas(faixas), D(valor)).rotulo


ROIC: Faixas = {">=20%": 9, "15-20%": 8, "10-15%": 6, "6-10%": 4, "<6%": 2}
DIVIDA: Faixas = {
    "caixa líquido": 10,
    "<=1.0": 8,
    "1.0-2.0": 6,
    "2.0-3.0": 4,
    "3.0-3.5": 2,
    ">3.5": "VETO",
}


@pytest.mark.parametrize(
    ("valor", "rotulo"),
    [
        ("0.2", ">=20%"),  # comparador inclusivo manda
        ("0.19999", "15-20%"),
        ("0.15", "15-20%"),  # borda entre intervalos: nota maior
        ("0.06", "6-10%"),  # "<6%" exclui 6
        ("-0.5", "<6%"),
    ],
)
def test_bordas_roic(valor: str, rotulo: str) -> None:
    assert _rotulo(ROIC, valor) == rotulo


@pytest.mark.parametrize(
    ("valor", "rotulo"),
    [
        ("-0.01", "caixa líquido"),
        ("0", "<=1.0"),  # "<=1.0" ao lado de "caixa líquido" começa em 0
        ("1.0", "<=1.0"),
        ("2.0", "1.0-2.0"),  # nota maior (6 > 4): aqui "melhor" é menor
        ("3.5", "3.0-3.5"),  # ">3.5" deixa 3,5 para baixo
        ("3.51", ">3.5"),
    ],
)
def test_bordas_divida(valor: str, rotulo: str) -> None:
    assert _rotulo(DIVIDA, valor) == rotulo


def test_veto_tem_nota_none() -> None:
    assert faixa_do_valor(interpretar_faixas(DIVIDA), D(4)).nota is None


def test_negativos_e_sem_percentual() -> None:
    margem: Faixas = {"-10 a 10%": 5, "-25 a -10%": 3, "< -25%": 1, ">=10%": 8}
    assert _rotulo(margem, "-0.1") == "-10 a 10%"
    assert _rotulo(margem, "-0.25") == "-25 a -10%"
    assert _rotulo(margem, "0.1") == ">=10%"
    assert _rotulo({"<=20": 9, ">20": 1}, "20") == "<=20"


@pytest.mark.parametrize(
    ("faixas", "erro"),
    [
        ({">=20%": 9, "15-19%": 8, "<15%": 2}, "buraco entre"),
        ({">=20%": 9, "15-25%": 8, "<15%": 2}, "sobrepõem"),
        ({">=20%": 9, "<=20%": 2}, "sobrepõem em"),
        ({">20%": 9, "<20%": 2}, "deixam buraco"),
        ({">=20%": 9, "15-20%": 8}, "buraco abaixo"),
        ({"<5": 2, "5-10": 8}, "buraco acima"),
        ({">=20%": 9, "<20": 2}, "mistura"),
        ({"20-15%": 9}, "não é menor"),
        ({"cerca de 10%": 9}, "formato desconhecido"),
        ({}, "sem faixas"),
        ({"caixa líquido": 10, "<0": 8, ">=0": 2}, "já cobertos"),
    ],
)
def test_regua_ambigua_falha_alto(faixas: Faixas, erro: str) -> None:
    with pytest.raises(ValueError, match=erro):
        interpretar_faixas(faixas)


def test_todas_as_reguas_do_yaml_sao_validas() -> None:
    assert validar_reguas(carregar_rubricas()) == 11  # 7 do fundamentalista + 4 do valuation


def test_regua_com_buraco_no_yaml_falha_com_o_nome(tmp_path: Path) -> None:
    texto = ARQUIVO_RUBRICAS.read_text().replace('"15-20%": 8', '"15-19%": 8')
    (tmp_path / "r.yaml").write_text(texto)
    with pytest.raises(ValueError, match=r"financeiras\.rentabilidade\.faixas: buraco"):
        validar_reguas(carregar_rubricas(tmp_path / "r.yaml"))


def test_veto_da_regua_bate_com_o_config() -> None:
    """A rubrica repete o limite de dívida dos vetos do config: os dois têm que coincidir."""
    sub = carregar_rubricas().fundamentalista.empresas_nao_financeiras.subcriterios
    assert sub["endividamento"].faixas is not None
    vetos = [f for f in interpretar_faixas(sub["endividamento"].faixas) if f.nota is None]
    limite = D(str(carregar_config().vetos.divida_liquida_ebitda_max))
    assert vetos == [Faixa(">3.5", None, limite, None, False, False)]


def _regua(caminho: str) -> Faixas:
    r = carregar_rubricas()
    grupo, nome, campo = caminho.split(".")
    alvo = r.valuation if grupo == "valuation" else getattr(r.fundamentalista, grupo)
    faixas: Faixas | None = getattr(alvo.subcriterios[nome], campo)
    assert faixas is not None
    return faixas


@pytest.mark.parametrize(
    ("caminho", "valor", "nota"),
    [
        ("empresas_nao_financeiras.rentabilidade.faixas", "0.06", 4),
        ("empresas_nao_financeiras.rentabilidade.faixas", "0.10", 6),
        ("empresas_nao_financeiras.rentabilidade.faixas", "0.15", 8),
        ("empresas_nao_financeiras.rentabilidade.faixas", "0.20", 9),
        ("empresas_nao_financeiras.endividamento.faixas", "0", 8),
        ("empresas_nao_financeiras.endividamento.faixas", "1.0", 8),
        ("empresas_nao_financeiras.endividamento.faixas", "2.0", 6),
        ("empresas_nao_financeiras.endividamento.faixas", "3.0", 4),
        ("empresas_nao_financeiras.endividamento.faixas", "3.5", 2),
        ("empresas_nao_financeiras.crescimento.faixas", "0", 5),
        ("empresas_nao_financeiras.crescimento.faixas", "0.05", 7),
        ("empresas_nao_financeiras.crescimento.faixas", "0.10", 7),
        ("empresas_nao_financeiras.geracao_caixa.faixas", "0.5", 4),
        ("empresas_nao_financeiras.geracao_caixa.faixas", "0.8", 7),
        ("empresas_nao_financeiras.geracao_caixa.faixas", "1.0", 7),
        ("bancos.rentabilidade.faixas", "0.10", 5),
        ("bancos.rentabilidade.faixas", "0.15", 7),
        ("bancos.rentabilidade.faixas", "0.20", 9),
        ("bancos.eficiencia.faixas", "0.40", 7),
        ("bancos.eficiencia.faixas", "0.50", 7),
        ("bancos.eficiencia.faixas", "0.60", 4),
        ("seguradoras.subscricao.faixas", "0.85", 7),
        ("seguradoras.subscricao.faixas", "0.95", 7),
        ("seguradoras.subscricao.faixas", "1.00", 4),
        ("valuation.margem_seguranca_dcf.faixas_margem", "-0.25", 3),
        ("valuation.margem_seguranca_dcf.faixas_margem", "-0.10", 5),
        ("valuation.margem_seguranca_dcf.faixas_margem", "0.10", 6),
        ("valuation.margem_seguranca_dcf.faixas_margem", "0.25", 8),
        ("valuation.margem_seguranca_dcf.faixas_margem", "0.40", 10),
        ("valuation.multiplo_vs_historico.faixas", "20", 9),
        ("valuation.multiplo_vs_historico.faixas", "40", 7),
        ("valuation.multiplo_vs_historico.faixas", "60", 5),
        ("valuation.multiplo_vs_historico.faixas", "80", 3),
        # pares: múltiplo / mediana - 1 (negativo = desconto); borda entre "a-b" = nota maior
        ("valuation.multiplo_vs_pares.faixas", "-0.30", 9),
        ("valuation.multiplo_vs_pares.faixas", "-0.2999", 7),
        ("valuation.multiplo_vs_pares.faixas", "-0.10", 7),
        ("valuation.multiplo_vs_pares.faixas", "0", 5),
        ("valuation.multiplo_vs_pares.faixas", "0.10", 5),
        ("valuation.multiplo_vs_pares.faixas", "0.1001", 3),
        ("valuation.multiplo_vs_pares.faixas", "0.30", 3),
        ("valuation.multiplo_vs_pares.faixas", "0.3001", 1),
        # rendimento: earnings yield - NTN-B real
        ("valuation.rendimento_vs_renda_fixa.faixas", "0.05", 8),
        ("valuation.rendimento_vs_renda_fixa.faixas", "0.0499", 5),
        ("valuation.rendimento_vs_renda_fixa.faixas", "0.02", 5),
        ("valuation.rendimento_vs_renda_fixa.faixas", "0.0199", 2),
        ("valuation.rendimento_vs_renda_fixa.faixas", "-0.10", 2),
    ],
)
def test_bordas_de_todas_as_reguas_reais(caminho: str, valor: str, nota: int) -> None:
    assert faixa_do_valor(interpretar_faixas(_regua(caminho)), D(valor)).nota == nota
