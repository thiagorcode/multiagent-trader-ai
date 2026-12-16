"""Indicadores com valores conhecidos, calculados à mão (R$ milhões)."""

from decimal import Decimal

import pytest

from trader_ai.calculo.contas import Fundamentos, TipoPlano
from trader_ai.calculo.indicadores import (
    aliquota_efetiva,
    cagr_real,
    cobertura_juros,
    desvio_padrao,
    divida_liquida_ebitda,
    ebitda_negativo_com_divida,
    eficiencia_bancaria,
    estresse,
    fco_sobre_lucro,
    indice_combinado,
    margem_bruta,
    margem_ebit,
    margem_ebitda,
    margem_liquida,
    media,
    roe,
    roic,
    variacao_ebitda_por_pib,
)

D = Decimal


def _industria(*, consolidado: bool = True, **mudancas: Decimal | None) -> Fundamentos:
    base: dict[str, Decimal | None] = {
        "resultado_bruto": D(400),
        "ebit": D(200),
        "ebitda": D(250),
        "despesa_financeira": D(50),
        "lucro_antes_ir": D(150),
        "ir": D(-45),
        "divida_bruta": D(600),
        "caixa": D(100),
        "fco": D(120),
        "capex": D(80),
    }
    base.update(mudancas)
    return Fundamentos(
        TipoPlano.GERAL, D(1000), D(105), D(105), D(900), D(1000), consolidado, **base
    )


def test_margens() -> None:
    f = _industria()
    assert (margem_bruta(f), margem_ebit(f), margem_ebitda(f), margem_liquida(f)) == (
        D("0.4"),
        D("0.2"),
        D("0.25"),
        D("0.105"),
    )


def test_roic_com_aliquota_efetiva() -> None:
    f = _industria()
    assert aliquota_efetiva(f) == D("0.3")  # 45 / 150
    # NOPAT 200 x 0,7 = 140; capital 1000 + 600 - 100 = 1500
    assert roic(f) == D(140) / D(1500)


@pytest.mark.parametrize(
    ("ir", "lai"), [(D(10), D(150)), (D(-100), D(150)), (D(-5), D(-20)), (None, D(150))]
)
def test_aliquota_sem_sentido_usa_a_nominal(ir: Decimal | None, lai: Decimal) -> None:
    assert aliquota_efetiva(_industria(ir=ir, lucro_antes_ir=lai)) == D("0.34")


def test_divida_liquida_e_cobertura() -> None:
    f = _industria()
    assert divida_liquida_ebitda(f) == D(2)  # (600 - 100) / 250
    assert cobertura_juros(f) == D(4)  # 200 / 50
    assert divida_liquida_ebitda(_industria(caixa=D(700))) == D("-0.4")  # caixa líquido


@pytest.mark.parametrize(
    "mudanca",
    [{"ebitda": D(0)}, {"ebitda": D(-10)}, {"ebitda": None}, {"caixa": None}],
)
def test_divida_ebitda_sem_sentido_e_none(mudanca: dict[str, Decimal | None]) -> None:
    assert divida_liquida_ebitda(_industria(**mudanca)) is None  # type: ignore[arg-type]


def test_sem_divida_nao_tem_cobertura_infinita() -> None:
    assert cobertura_juros(_industria(despesa_financeira=D(0))) is None


def test_roic_capital_negativo_e_none() -> None:
    assert roic(_industria(caixa=D(5000))) is None


def test_banco() -> None:
    # Itaú 2025 (contas da CVM): adm 79.176 / (167.780 + 0)
    f = Fundamentos(
        TipoPlano.BANCO,
        D(387118),
        D(44857),
        D(45849),
        D(204501),
        D(215076),
        resultado_bruto=D(167780),
        receita_servicos=D(0),
        despesas_administrativas=D(79176),
    )
    assert roe(f) == D(44857) / D(204501)
    assert eficiencia_bancaria(f) == D(79176) / D(167780)
    assert roic(f) is None and divida_liquida_ebitda(f) is None
    assert margem_bruta(f) is None  # "resultado bruto" de banco não é margem bruta
    assert margem_liquida(f) is None  # "receita" de banco não é comparável


def test_indice_combinado_seguradora() -> None:
    # IRB 2025: (4.632,662 + 29,559) / 5.211,349 ~ 89,5%
    f = Fundamentos(
        TipoPlano.SEGURADORA,
        D("5211.349"),
        D("390.945"),
        D("390.945"),
        D("5282.7"),
        D("5282.7"),
        despesas_seguros=D("4632.662"),
        despesas_administrativas=D("29.559"),
    )
    assert round(indice_combinado(f) or 0, 4) == D("0.8946")
    sem_receita = Fundamentos(
        TipoPlano.SEGURADORA,
        D(0),
        D(1),
        D(1),
        D(1),
        D(1),
        despesas_seguros=D(1),
        despesas_administrativas=D(1),
    )
    assert indice_combinado(sem_receita) is None


def _ebit(*valores: int | None, consolidado: bool = True) -> list[Fundamentos]:
    return [_industria(ebit=None if v is None else D(v), consolidado=consolidado) for v in valores]


def _so_ebit(f: Fundamentos) -> Decimal | None:
    return f.ebit


def test_media_e_desvio_exigem_todos_os_anos() -> None:
    assert media(_ebit(1, 10, 20, 30), _so_ebit, 3) == D(20)
    assert media(_ebit(10, None, 30), _so_ebit, 3) is None
    assert media(_ebit(10, 30), _so_ebit, 3) is None
    assert round(desvio_padrao(_ebit(1, 3, 1, 3, 1), _so_ebit, 5) or 0, 6) == D("0.979796")
    assert desvio_padrao(_ebit(1, 1), _so_ebit, 5) is None


def test_cagr_real() -> None:
    # 100 -> 200 em 5 intervalos (6 balanços) com IPCA acumulado de 25%: (1,6)^(1/5) - 1 ~ 9,86%
    assert round(cagr_real(_ebit(100, 0, 0, 0, 0, 200), _so_ebit, 5, D("0.25")) or 0, 4) == D(
        "0.0986"
    )
    assert cagr_real(_ebit(100, 1, 1, 1, 1, 100), _so_ebit, 5, D(0)) == 0
    assert cagr_real(_ebit(-10, 1, 1, 1, 1, 100), _so_ebit, 5, D(0)) is None  # prejuízo na base
    assert cagr_real(_ebit(100, 1, 1, 1, 1, 0), _so_ebit, 5, D(0)) is None
    assert cagr_real(_ebit(100, 1, 1, 1, 200), _so_ebit, 5, D(0)) is None  # só 4 intervalos


def test_serie_com_base_mista_nao_vira_indicador() -> None:
    """Consolidado num ano e individual em outro: perímetros diferentes (41 empresas em 2021-25)."""
    mista = [*_ebit(100, 110), *_ebit(120, consolidado=False)]
    assert media(mista, _so_ebit, 3) is None
    assert desvio_padrao(mista, _so_ebit, 3) is None
    assert cagr_real(mista, _so_ebit, 2, D(0)) is None
    assert fco_sobre_lucro(mista) is None
    assert media(_ebit(100, 110, 120, consolidado=False), _so_ebit, 3) == D(110)


def test_fco_sobre_lucro_soma_os_anos() -> None:
    serie = [_industria(fco=D(v)) for v in (90, 120, 105)]
    assert fco_sobre_lucro(serie) == D(315) / D(315)
    assert fco_sobre_lucro([*serie[:2], _industria(fco=None)]) is None
    assert fco_sobre_lucro(serie[:2]) is None
    # base consolidada: lucro com não controladores (o FCO também é consolidado)
    from dataclasses import replace

    com_minoritarios = [replace(f, lucro_total=D(140)) for f in serie]
    assert fco_sobre_lucro(com_minoritarios) == D(315) / D(420)
    # arrendamento é dívida: o aluguel pago (no financiamento) sai do FCO
    com_aluguel = [replace(f, arrendamento_pago=D(30)) for f in serie]
    assert fco_sobre_lucro(com_aluguel) == D(225) / D(315)


def test_ebitda_negativo_com_divida_e_veto() -> None:
    assert ebitda_negativo_com_divida(_industria(ebitda=D(-5)))  # dívida líquida 500
    assert divida_liquida_ebitda(_industria(ebitda=D(-5))) is None
    assert not ebitda_negativo_com_divida(_industria(ebitda=D(-5), caixa=D(900)))  # caixa líquido
    assert not ebitda_negativo_com_divida(_industria())


def test_ganho_financeiro_nao_vira_cobertura() -> None:
    assert cobertura_juros(_industria(despesa_financeira=D(-10))) is None


def test_estresse_selic_e_operacao() -> None:
    # Selic 10% -> 15% (juros x1,5 = 75); EBITDA -20% (250 -> 200), EBIT 200 -> 150
    divida, cobertura = estresse(
        _industria(), selic_atual=D("0.10"), selic_cenario=D("0.15"), variacao_ebitda=D("-0.2")
    )
    assert divida == D("2.5")  # 500 / 200
    assert cobertura == D(2)  # 150 / 75


def test_estresse_sem_ebitda_e_none() -> None:
    r = estresse(
        _industria(ebitda=None), selic_atual=D("0.1"), selic_cenario=D("0.1"), variacao_ebitda=D(0)
    )
    assert r == (None, None)


def test_pib_vira_variacao_de_ebitda_pela_matriz() -> None:
    # varejo (atividade = 2), PIB 2 p.p. abaixo, elasticidade 1,5 -> EBITDA -6%
    assert variacao_ebitda_por_pib(2, D("-0.02"), D("1.5")) == D("-0.06")
    assert variacao_ebitda_por_pib(0, D("-0.05"), D("1.5")) == 0  # setor insensível
    v = variacao_ebitda_por_pib(2, D("-0.02"), D("1.5"))
    divida, _ = estresse(
        _industria(), selic_atual=D("0.1"), selic_cenario=D("0.1"), variacao_ebitda=v
    )
    assert divida == D(500) / D(235)  # EBITDA 250 -> 235


def test_coluna_do_pib_existe_na_matriz() -> None:
    from trader_ai.calculo.indicadores import COLUNA_MATRIZ_PIB
    from trader_ai.config.carregar import carregar_config

    assert COLUNA_MATRIZ_PIB in carregar_config().matriz_sensibilidade.colunas
