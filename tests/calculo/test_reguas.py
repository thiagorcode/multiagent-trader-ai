"""Parser das faixas: bordas, formas aceitas, erros e todas as réguas do YAML real."""

from decimal import Decimal

import pytest

from trader_ai.calculo.reguas import Faixa, faixa_do_valor, interpretar_faixas
from trader_ai.config.carregar import carregar_config, carregar_rubricas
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
    ],
)
def test_regua_ambigua_falha_alto(faixas: Faixas, erro: str) -> None:
    with pytest.raises(ValueError, match=erro):
        interpretar_faixas(faixas)


def _todas_as_reguas() -> dict[str, Faixas]:
    r = carregar_rubricas()
    grupos = {
        **{
            f"fundamentalista.{g}": getattr(r.fundamentalista, g)
            for g in ("empresas_nao_financeiras", "bancos", "seguradoras")
        },
        "valuation": r.valuation,
        "comportamental": r.comportamental,
    }
    reguas: dict[str, Faixas] = {}
    for g, grupo in grupos.items():
        for nome, sub in grupo.subcriterios.items():
            for campo in ("faixas", "faixas_margem"):
                faixas = getattr(sub, campo)
                if faixas:
                    reguas[f"{g}.{nome}.{campo}"] = faixas
    return reguas


def test_todas_as_reguas_do_yaml_sao_validas() -> None:
    reguas = _todas_as_reguas()
    assert len(reguas) >= 9  # 7 do fundamentalista + 2 do valuation
    for nome, faixas in reguas.items():
        regua = interpretar_faixas(faixas)
        assert regua[0].minimo is None and regua[-1].maximo is None, nome


def test_veto_da_regua_bate_com_o_config() -> None:
    """A rubrica repete o limite de dívida dos vetos do config: os dois têm que coincidir."""
    sub = carregar_rubricas().fundamentalista.empresas_nao_financeiras.subcriterios
    assert sub["endividamento"].faixas is not None
    vetos = [f for f in interpretar_faixas(sub["endividamento"].faixas) if f.nota is None]
    limite = D(str(carregar_config().vetos.divida_liquida_ebitda_max))
    assert vetos == [Faixa(">3.5", None, limite, None, False, False)]
