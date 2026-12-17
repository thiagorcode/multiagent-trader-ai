"""Nota calculada do Valuation com a rubrica real e números feitos à mão.

Cenário base (não financeira, 6 DFPs iguais de 2020 a 2025, 100 ações, preço 10):
- k = (1 + 5% NTN-B + 5% prêmio) x (1 + 0% IPCA) - 1 = 10%; g = 0%; receita constante -> CAGR 0.
- caixa base = FCO 200 - (EBITDA 250 - EBIT 200) = 150 (sem minoritários); com crescimento 0 o
  DCF ao acionista vale 150 / 10% = 1500 (sem mexer em dívida e caixa); preço justo 15;
  margem 50% -> 10.
- P/L atual = 1000 / 100 = 10; histórico: 8 meses a P/L 8 e 32 a P/L 12 -> percentil 20 -> 9.
- pares 14, 15, 16: mediana 15, 10/15 - 1 = -33% -> 9.
- earnings yield 100/1000 = 10% - 5% = 5 p.p. -> 8.
Nota = 0,35x10 + 0,30x9 + 0,20x9 + 0,15x8 = 9,2.
"""

from datetime import date
from decimal import Decimal
from typing import Any

import pytest

from trader_ai.calculo.contas import Fundamentos, GrupoRubrica, TipoPlano
from trader_ai.calculo.fundamentalista import NotaCalculada, NotaSubcriterio, Situacao
from trader_ai.calculo.valuation import (
    EntradaValuation,
    Multiplos,
    ano_disponivel,
    multiplos,
    nota_valuation,
    percentil,
    taxa_desconto,
)
from trader_ai.config.carregar import carregar_rubricas

D = Decimal
RUBRICA = carregar_rubricas().valuation
NF = GrupoRubrica.NAO_FINANCEIRA
EPS = D("1e-20")


def _ano(**mudancas: Any) -> Fundamentos:
    base: dict[str, Any] = {
        "ebit": D(200),
        "ebitda": D(250),
        "divida_bruta": D(600),
        "caixa": D(100),
        "fco": D(200),
        "arrendamento_pago": D(50),  # não entra no caixa base (a depreciação já cobre o aluguel)
    }
    base.update(mudancas)
    receita = base.pop("receita", D(1000))
    lucro = base.pop("lucro", D(100))
    pl = base.pop("pl", D(900))
    lucro_total = base.pop("lucro_total", lucro)
    pl_total = base.pop("pl_total", pl)
    tipo = base.pop("tipo", TipoPlano.GERAL)
    return Fundamentos(tipo, receita, lucro, lucro_total, pl, pl_total, True, **base)


def _meses(precos: list[int]) -> list[tuple[date, Decimal]]:
    """Valor de mercado (P/L x lucro 100) nos fins de mês a partir de abr/2022 (DFP disponível:
    2021 a 2024)."""
    meses = [(2022 + (3 + i) // 12, (3 + i) % 12 + 1) for i in range(len(precos))]
    return [(date(a, m, 28), D(p) * 100) for (a, m), p in zip(meses, precos, strict=True)]


HISTORICO = _meses([8] * 8 + [12] * 32)
PARES = [Multiplos(p_l=D(14)), Multiplos(p_l=D(15)), Multiplos(p_l=D(16))]


def _entrada(serie: list[Fundamentos] | None = None, **kw: Any) -> EntradaValuation:
    serie = [_ano() for _ in range(6)] if serie is None else serie
    padrao: dict[str, Any] = {
        "preco": D(10),
        "acoes": D(100),
        "juro_real_ntnb": D("0.05"),
        "ipca_longo": D(0),
        "valor_mercado_mensal": HISTORICO,
        "pares": PARES,
        "dividendos_pagos": D(50),
    }
    padrao.update(kw)
    return EntradaValuation(serie, list(range(2020, 2020 + len(serie))), **padrao)


def _nota(entrada: EntradaValuation, grupo: GrupoRubrica = NF, **premissas: float) -> NotaCalculada:
    p = RUBRICA.premissas.model_copy(update=premissas) if premissas else None
    return nota_valuation(RUBRICA, grupo, entrada, p)


def _sub(n: NotaCalculada, nome: str) -> NotaSubcriterio:
    return next(s for s in n.subcriterios if s.nome == nome)


# ------------------------------------------------------------------ nota final


def test_nota_final_do_cenario_base() -> None:
    n = _nota(_entrada())
    assert [(s.nome, s.nota) for s in n.subcriterios] == [
        ("margem_seguranca_dcf", D(10)),
        ("multiplo_vs_historico", D(9)),
        ("multiplo_vs_pares", D(9)),
        ("rendimento_vs_renda_fixa", D(8)),
    ]
    assert n.nota == D("9.2")
    assert n.fracao_com_dado == 1
    assert n.alertas == ()


def test_um_subcriterio_faltando_renormaliza() -> None:
    n = _nota(_entrada(pares=PARES[:2]))  # 2 pares < mínimo 3
    assert _sub(n, "multiplo_vs_pares").situacao is Situacao.SEM_DADO
    assert n.fracao_com_dado == D("0.8")
    assert n.nota == (D("3.5") + D("2.7") + D("1.2")) / D("0.8")  # 9,25


def test_historico_faltando_fica_no_limite_de_70_por_cento() -> None:
    n = _nota(_entrada(valor_mercado_mensal=()))
    assert n.fracao_com_dado == D("0.7")
    assert n.nota is not None
    assert abs(n.nota - (D("3.5") + D("1.8") + D("1.2")) / D("0.7")) < EPS


def test_dois_subcriterios_faltando_fica_sem_nota() -> None:
    n = _nota(_entrada(valor_mercado_mensal=(), pares=()))  # sem histórico (30%) e sem pares (20%)
    assert [s.nome for s in n.subcriterios if s.nota is None] == [
        "multiplo_vs_historico",
        "multiplo_vs_pares",
    ]
    assert n.fracao_com_dado == D("0.5")
    assert n.nota is None
    assert "nota calculada sem valor" in n.alertas[-1]


def test_so_o_dcf_faltando_ja_deixa_sem_nota() -> None:
    n = _nota(_entrada(ipca_longo=None))  # sem IPCA longo: sem taxa (o rendimento só usa NTN-B)
    assert _sub(n, "margem_seguranca_dcf").situacao is Situacao.SEM_DADO
    assert n.fracao_com_dado == D("0.65")
    assert n.nota is None


# ------------------------------------------------------------------ DCF / Gordon


def test_taxa_de_desconto_compoe_juro_real_premio_e_ipca() -> None:
    assert taxa_desconto(D("0.07"), D("0.05"), D("0.04")) == D("1.12") * D("1.04") - 1


def test_dcf_com_caixa_de_manutencao() -> None:
    s = _sub(_nota(_entrada()), "margem_seguranca_dcf")
    assert s.valores["caixa_base_3a"] == 150
    assert s.valores["fracao_controladores"] == 1
    assert s.valores["crescimento_anos_1_5"] == 0
    assert abs(s.valores["valor_acionista"] - 1500) < EPS  # type: ignore[operator]
    assert abs(s.valores["preco_justo"] - 15) < EPS  # type: ignore[operator]
    assert "lucro_medio_3a" not in s.valores


def test_dcf_cai_para_o_lucro_quando_o_caixa_e_negativo() -> None:
    # FCO 40 - depreciação 50 = -10 -> lucro médio 100 -> 1000 -> 10; margem 0
    serie = [_ano(fco=D(40)) for _ in range(6)]
    s = _sub(_nota(_entrada(serie)), "margem_seguranca_dcf")
    assert s.valores["lucro_medio_3a"] == 100
    assert abs(s.valores["preco_justo"] - 10) < EPS  # type: ignore[operator]
    assert s.nota == 5


def test_arrendamento_pago_nao_muda_o_caixa_base() -> None:
    serie = [_ano(arrendamento_pago=None) for _ in range(6)]
    s = _sub(_nota(_entrada(serie)), "margem_seguranca_dcf")
    assert s.valores["caixa_base_3a"] == 150


def test_minoritarios_80_por_cento_reduzem_o_caixa_base() -> None:
    # lucro 100 de 500 consolidados: fração 20%; caixa base 150 x 0,2 = 30 -> 300 / 100 = 3
    serie = [_ano(lucro_total=D(500)) for _ in range(6)]
    s = _sub(_nota(_entrada(serie)), "margem_seguranca_dcf")
    assert s.valores["caixa_base_consolidado_3a"] == 150
    assert s.valores["fracao_controladores"] == D("0.2")
    assert s.valores["caixa_base_3a"] == 30
    assert abs(s.valores["preco_justo"] - 3) < EPS  # type: ignore[operator]
    assert s.nota == 1  # margem -70%


def test_fracao_usa_so_anos_com_lucro_total_positivo() -> None:
    # anos válidos: 100/500 = 0,2 e 100/200 = 0,5 -> média 0,35; o de lucro total -50 fica fora
    serie = [_ano() for _ in range(3)] + [
        _ano(lucro_total=D(500)),
        _ano(lucro_total=D(-50)),
        _ano(lucro_total=D(200)),
    ]
    s = _sub(_nota(_entrada(serie)), "margem_seguranca_dcf")
    assert s.valores["fracao_controladores"] == D("0.35")


def test_fracao_fora_de_0_1_e_limitada_com_alerta() -> None:
    # 100/50 = 2 -> 1; -50/100 = -0,5 -> 0; 100/100 = 1 -> média (1 + 0 + 1) / 3
    serie = [_ano() for _ in range(3)] + [
        _ano(lucro_total=D(50)),
        _ano(lucro=D(-50), lucro_total=D(100)),
        _ano(),
    ]
    n = _nota(_entrada(serie))
    s = _sub(n, "margem_seguranca_dcf")
    assert s.valores["fracao_controladores"] == D(2) / 3
    fora = [a for a in n.alertas if "fora de [0, 1]" in a]
    assert len(fora) == 2
    assert "= 2.00" in fora[0] and "= -0.50" in fora[1]


def test_sem_ano_com_lucro_total_positivo_fica_sem_dado() -> None:
    serie = [_ano(lucro_total=D(-50)) for _ in range(6)]
    s = _sub(_nota(_entrada(serie)), "margem_seguranca_dcf")
    assert s.situacao is Situacao.SEM_DADO
    assert s.motivo is not None and "fração dos controladores" in s.motivo


def test_dcf_sem_dado_com_caixa_e_lucro_negativos() -> None:
    serie = [_ano(fco=D(40), lucro=D(-10)) for _ in range(6)]
    s = _sub(_nota(_entrada(serie)), "margem_seguranca_dcf")
    assert s.situacao is Situacao.SEM_DADO
    assert s.valores["preco_justo"] is None
    assert s.motivo is not None and "lucro médios" in s.motivo


def test_dcf_crescimento_limitado_ao_teto() -> None:
    # receita 1000 -> 3000 em 5 anos: CAGR 24,6% -> teto 15%
    serie = [_ano(receita=D(1000 + 400 * i)) for i in range(6)]
    s = _sub(_nota(_entrada(serie)), "margem_seguranca_dcf")
    assert s.valores["crescimento_anos_1_5"] == D("0.15")
    fluxos = [150 * D("1.15") ** t for t in range(1, 6)]
    firma = (
        sum(f / D("1.1") ** t for t, f in enumerate(fluxos, 1))
        + fluxos[-1] / D("0.1") / D("1.1") ** 5
    )
    assert abs(s.valores["valor_acionista"] - firma) < EPS  # type: ignore[operator]


def test_dcf_sem_seis_dfps_usa_o_piso_com_alerta() -> None:
    n = _nota(_entrada([_ano() for _ in range(5)]))
    s = _sub(n, "margem_seguranca_dcf")
    assert s.valores["crescimento_sem_historico"] == 1
    assert s.valores["crescimento_anos_1_5"] == 0
    assert abs(s.valores["preco_justo"] - 15) < EPS  # type: ignore[operator]
    assert any(a.startswith("crescimento_sem_historico") for a in n.alertas)


# k = (1 + 7,22% + 5%) x 1,04 - 1 = 16,7088%; g = 4% (valores reais de dez/2026)
REAIS = {"juro_real_ntnb": D("0.0722"), "ipca_longo": D("0.04")}


@pytest.mark.parametrize(
    ("crescimento", "multiplo"),
    [("0", "7.0"), ("0.04", "8.18"), ("0.08", "9.54"), ("0.20", "12.39")],  # 20% -> teto 15%
)
def test_multiplo_preco_justo_sobre_caixa_com_taxas_reais(crescimento: str, multiplo: str) -> None:
    serie = [_ano(receita=D(1000) * (1 + D(crescimento)) ** i) for i in range(6)]
    s = _sub(_nota(_entrada(serie, **REAIS)), "margem_seguranca_dcf")
    caixa = s.valores["caixa_base_3a"]
    assert caixa == 150
    assert abs(s.valores["valor_acionista"] / caixa - D(multiplo)) < D("0.01")  # type: ignore[operator]


@pytest.mark.parametrize(("lucro", "p_vp"), [(150, "0.87"), (200, "1.26"), (220, "1.42")])
def test_gordon_com_taxas_reais(lucro: int, p_vp: str) -> None:
    serie = [_ano(tipo=TipoPlano.BANCO, lucro=D(lucro), pl=D(1000)) for _ in range(6)]
    s = _sub(_nota(_entrada(serie, **REAIS), GrupoRubrica.BANCO), "margem_seguranca_dcf")
    assert abs(s.valores["p_vp_justo"] - D(p_vp)) < D("0.01")  # type: ignore[operator]


def test_taxa_menor_ou_igual_ao_crescimento_fica_sem_dado_com_motivo() -> None:
    # k = (1 + 5% - 6%) x 1,04 - 1 = 2,96% <= g = 4%
    n = _nota(_entrada(ipca_longo=D("0.04")), premio_risco=-0.06)
    s = _sub(n, "margem_seguranca_dcf")
    assert s.situacao is Situacao.SEM_DADO
    assert s.motivo is not None and "taxa de desconto 2.96% <= crescimento" in s.motivo
    assert not any("taxa de desconto" in a for a in n.alertas)  # sem alerta duplicado


def test_gordon_para_banco() -> None:
    # ROE 150/1000 = 15%; P/VP justo = (15% - 0) / (10% - 0) = 1,5; VPA 10 -> 15; preço 12: +25%
    serie = [_ano(tipo=TipoPlano.BANCO, lucro=D(150), pl=D(1000)) for _ in range(6)]
    s = _sub(_nota(_entrada(serie, preco=D(12)), GrupoRubrica.BANCO), "margem_seguranca_dcf")
    assert s.valores["p_vp_justo"] == D("1.5")
    assert s.valores["preco_justo"] == 15
    assert s.valores["margem_seguranca"] == D("0.25")
    assert s.nota == 8  # borda 25%: "25-40%" (8) ganha de "10-25%" (6)


def test_gordon_com_roe_abaixo_do_crescimento_fica_sem_dado() -> None:
    serie = [_ano(tipo=TipoPlano.BANCO, lucro=D(30), pl=D(1000)) for _ in range(6)]  # ROE 3%
    s = _sub(
        _nota(_entrada(serie, ipca_longo=D("0.04")), GrupoRubrica.BANCO), "margem_seguranca_dcf"
    )
    assert s.situacao is Situacao.SEM_DADO


def test_alerta_de_armadilha_acima_de_60_por_cento() -> None:
    n = _nota(_entrada(preco=D(9)))  # 15 / 9 - 1 = 66,7%
    assert any("armadilha" in a for a in n.alertas)


# ------------------------------------------------------------------ histórico


def test_ano_do_dfp_disponivel_vira_em_abril() -> None:
    assert ano_disponivel(date(2025, 3, 31)) == 2023
    assert ano_disponivel(date(2025, 4, 30)) == 2024


@pytest.mark.parametrize(
    ("abaixo", "iguais", "acima", "esperado", "nota"),
    [
        (8, 0, 32, 20, 9),  # borda "<=20"
        (16, 0, 24, 40, 7),  # borda entre "20-40" (7) e "40-60" (5): nota maior
        (0, 40, 0, 50, 5),  # tudo igual: mid-rank = 50
        (32, 0, 8, 80, 3),  # borda "60-80" (3) e ">80"
        (33, 0, 7, D("82.5"), 1),
    ],
)
def test_percentil_e_bordas(abaixo: int, iguais: int, acima: int, esperado: D, nota: int) -> None:
    precos = [8] * abaixo + [10] * iguais + [12] * acima
    assert percentil(D(10), [D(p) for p in precos]) == esperado
    s = _sub(_nota(_entrada(valor_mercado_mensal=_meses(precos))), "multiplo_vs_historico")
    assert s.valores["percentil_5a"] == esperado
    assert s.nota == nota


def test_historico_com_poucos_meses_fica_sem_dado() -> None:
    s = _sub(_nota(_entrada(valor_mercado_mensal=_meses([8] * 35))), "multiplo_vs_historico")
    assert s.situacao is Situacao.SEM_DADO
    assert s.valores["meses_validos"] == 35


def test_meses_sem_dfp_disponivel_ficam_fora() -> None:
    fora = [(date(2021, 2, 26), D(1))]  # pede o DFP de 2019, que não está na série
    s = _sub(_nota(_entrada(valor_mercado_mensal=fora + HISTORICO)), "multiplo_vs_historico")
    assert s.valores["meses_validos"] == 40


def test_lucro_negativo_usa_ev_ebitda() -> None:
    # EV = 1000 + 600 - 100 = 1500; EBITDA 250 -> 6
    serie = [_ano() for _ in range(5)] + [_ano(lucro=D(-10))]
    s = _sub(_nota(_entrada(serie)), "multiplo_vs_historico")
    assert s.valores["ev_ebitda"] == 6
    assert "p_l" not in s.valores


def test_ev_inclui_pl_dos_nao_controladores() -> None:
    # EV = 1000 + 600 - 100 + (1400 - 900) = 2000; EBITDA 250 -> 8
    assert multiplos(D(1000), _ano(pl_total=D(1400))).ev_ebitda == 8


def test_ev_negativo_nao_tem_ev_ebitda() -> None:
    # EV = 100 + 0 - 500 = -400 (caixa maior que valor de mercado + dívida)
    m = multiplos(D(100), _ano(divida_bruta=D(0), caixa=D(500)))
    assert m.ev_ebitda is None
    assert m.p_l == 1


@pytest.mark.parametrize("campo", ["juro_real_ntnb", "ipca_longo"])
def test_taxa_em_percentual_e_erro_de_unidade(campo: str) -> None:
    for invalido in (D("7.22"), D("-0.5")):
        kw: dict[str, Any] = {campo: invalido}
        with pytest.raises(ValueError, match="fora de"):
            _entrada(**kw)
    valido: dict[str, Any] = {campo: D("0.4999")}
    _entrada(**valido)


def test_multiplos() -> None:
    m = multiplos(D(1000), _ano())
    assert m == Multiplos(p_l=D(10), ev_ebitda=D(6), p_vp=D(1000) / D(900))
    assert multiplos(D(1000), _ano(lucro=D(0), ebitda=D(0), pl=D(-1))) == Multiplos()


# ------------------------------------------------------------------ pares


@pytest.mark.parametrize(
    ("pares", "nota"),
    [
        ([14, 15, 16], 9),  # -33%
        ([12, D("12.5"), 13], 7),  # 10 / 12,5 - 1 = -20%
        ([D("9.5"), 10, D("10.5")], 5),
        ([8, 8, 8], 3),  # +25%
        ([7, 7, 7], 1),  # +43%
    ],
)
def test_pares(pares: list[int | D], nota: int) -> None:
    s = _sub(_nota(_entrada(pares=[Multiplos(p_l=D(p)) for p in pares])), "multiplo_vs_pares")
    assert s.nota == nota


def test_pares_com_mediana_zero_ficam_sem_dado() -> None:
    # lucro <= 0 -> EV/EBITDA 6; pares EV/EBITDA -1, 0, 1 (montados à mão): mediana 0
    serie = [_ano() for _ in range(5)] + [_ano(lucro=D(-10))]
    pares = [Multiplos(ev_ebitda=D(v)) for v in (-1, 0, 1)]
    s = _sub(_nota(_entrada(serie, pares=pares)), "multiplo_vs_pares")
    assert s.situacao is Situacao.SEM_DADO
    assert s.motivo is not None and "mediana" in s.motivo


def test_pares_insuficientes_contam_so_os_com_o_mesmo_multiplo() -> None:
    pares = [Multiplos(p_l=D(15)), Multiplos(p_l=D(16)), Multiplos(ev_ebitda=D(5))]
    s = _sub(_nota(_entrada(pares=pares)), "multiplo_vs_pares")
    assert s.situacao is Situacao.SEM_DADO
    assert s.valores["pares_validos"] == 2


# ------------------------------------------------------------------ rendimento


def test_rendimento_informa_dividend_yield_sem_pontuar() -> None:
    s = _sub(_nota(_entrada()), "rendimento_vs_renda_fixa")
    assert s.valores["earnings_yield"] == D("0.1")
    assert s.valores["dividend_yield"] == D("0.05")
    assert s.valores["earnings_yield_menos_ntnb"] == D("0.05")
    assert s.nota == 8


def test_rendimento_com_prejuizo_tem_nota_minima() -> None:
    serie = [_ano() for _ in range(5)] + [_ano(lucro=D(-10))]
    assert _sub(_nota(_entrada(serie)), "rendimento_vs_renda_fixa").nota == 2


# ------------------------------------------------------------------ contrato


def test_entrada_rejeita_preco_ou_acoes_invalidos() -> None:
    with pytest.raises(ValueError, match="precisam ser > 0"):
        _entrada(preco=D(0))
    with pytest.raises(ValueError, match="ano faltando"):
        EntradaValuation([_ano(), _ano()], [2020, 2022], D(10), D(100), None, None)


def test_subcriterio_novo_na_rubrica_sem_calculo_e_erro() -> None:
    subs = dict(RUBRICA.subcriterios)
    subs["novo"] = subs["multiplo_vs_pares"]
    with pytest.raises(ValueError, match="sem cálculo"):
        nota_valuation(RUBRICA.model_copy(update={"subcriterios": subs}), NF, _entrada())
