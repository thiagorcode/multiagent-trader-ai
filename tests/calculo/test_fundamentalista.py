"""Nota calculada do Fundamentalista e vetos determinísticos, com a rubrica e o config reais."""

from dataclasses import replace
from decimal import Decimal
from typing import Any

import pytest

from trader_ai.calculo.contas import Fundamentos, GrupoRubrica, TipoPlano
from trader_ai.calculo.fundamentalista import (
    EntradaFundamentalista,
    NotaCalculada,
    NotaSubcriterio,
    Situacao,
    nota_fundamentalista,
)
from trader_ai.calculo.vetos import ResultadoVetos, vetos_deterministicos
from trader_ai.config.carregar import carregar_config, carregar_rubricas
from trader_ai.interfaces import MetricaPrudencial

D = Decimal
RUBRICA = carregar_rubricas().fundamentalista
CONFIG = carregar_config()
ADTV_LIQUIDO = D(50_000_000)


def _ano(receita: int, lucro: int, **mudancas: Decimal | None) -> Fundamentos:
    """Indústria: ROIC = 200 x 0,7 / 1500 = 9,3%; DL/EBITDA = 500 / 250 = 2,0; FCO/lucro 750/540."""
    base: dict[str, Decimal | None] = {
        "ebit": D(200),
        "ebitda": D(250),
        "lucro_antes_ir": D(150),
        "ir": D(-45),
        "divida_bruta": D(600),
        "caixa": D(100),
        "fco": D(250),
        "arrendamento_pago": D(0),
    }
    base.update(mudancas)
    lucro_d = D(lucro)
    return Fundamentos(TipoPlano.GERAL, D(receita), lucro_d, lucro_d, D(900), D(1000), True, **base)


def _serie(**ultimo: Decimal | None) -> list[Fundamentos]:
    # receita e lucro dobram em 5 anos; ultimo ano com as mudanças pedidas
    anos = [_ano(1000 + 200 * i, 100 + 20 * i) for i in range(6)]
    anos[-1] = replace(anos[-1], **ultimo)  # type: ignore[arg-type]
    return anos


def _entrada(serie: list[Fundamentos], **kw: Any) -> EntradaFundamentalista:
    return EntradaFundamentalista(serie, list(range(2020, 2020 + len(serie))), **kw)


def _nota(
    entrada: EntradaFundamentalista, grupo: GrupoRubrica = GrupoRubrica.NAO_FINANCEIRA
) -> NotaCalculada:
    return nota_fundamentalista(RUBRICA, grupo, entrada)


def _sub(nota: NotaCalculada, nome: str) -> NotaSubcriterio:
    return next(s for s in nota.subcriterios if s.nome == nome)


def test_industria_completa() -> None:
    n = _nota(_entrada(_serie(), ipca_acumulado=D("0.30")))
    rent, divida, margens, cresc, caixa = (
        _sub(n, k)
        for k in ("rentabilidade", "endividamento", "margens", "crescimento", "geracao_caixa")
    )
    assert (rent.faixas, rent.nota) == ({"roic_medio_3a": "6-10%"}, D(4))
    assert (divida.faixas, divida.nota) == (
        {"divida_liquida_ebitda": "1.0-2.0"},
        D(6),
    )  # 2,0 na borda
    assert margens.situacao is Situacao.A_INTERPRETAR and margens.nota is None
    assert margens.valores["margem_ebit"] is not None
    # receita e lucro: 2x em 5 anos / 1,3 de IPCA -> ~8,6% real ao ano -> "5-10%" (7) nos dois
    assert (cresc.faixas, cresc.nota) == (
        {"cagr_real_receita": "5-10%", "cagr_real_lucro": "5-10%"},
        D(7),
    )
    assert caixa.nota == D(9)  # FCO 750 / lucro 540 nos 3 últimos anos
    # (0,25x4 + 0,25x6 + 0,15x7 + 0,15x9) / 0,80 ; margens (0,20) fica para a IA
    assert n.fracao_com_dado == 1
    assert n.nota == (D("0.25") * 4 + D("0.25") * 6 + D("0.15") * 7 + D("0.15") * 9) / D("0.80")
    assert n.alertas == ()


def test_sem_dado_renormaliza_acima_do_minimo() -> None:
    n = _nota(_entrada(_serie(), ipca_acumulado=None))  # crescimento sem dado
    assert _sub(n, "crescimento").situacao is Situacao.SEM_DADO
    assert "cagr_real_receita" in (_sub(n, "crescimento").motivo or "")
    assert n.fracao_com_dado == D("0.65") / D("0.80")  # 0,8125 >= 0,7
    assert n.nota == (D("0.25") * 4 + D("0.25") * 6 + D("0.15") * 9) / D("0.65")


def test_abaixo_do_minimo_nao_vira_neutro() -> None:
    serie = _serie(ebitda=None)  # sem D&A: endividamento sem dado
    n = _nota(_entrada(serie, ipca_acumulado=None))
    assert n.fracao_com_dado == D("0.40") / D("0.80")
    assert n.nota is None
    assert "50%" in n.alertas[0] and "endividamento" in n.alertas[0]


def test_crescimento_com_um_indicador_so() -> None:
    serie = _serie()
    serie[0] = replace(serie[0], lucro=D(-10))  # prejuízo na base: CAGR do lucro sem sentido
    cresc = _sub(_nota(_entrada(serie, ipca_acumulado=D("0.30"))), "crescimento")
    assert cresc.situacao is Situacao.CALCULADA and cresc.nota == D(7)
    assert cresc.motivo == "sem valor (dado ausente ou base <= 0): cagr_real_lucro"


def test_divida_acima_do_limite_e_veto() -> None:
    serie = _serie(caixa=D(-400))  # DL 1000 / 250 = 4
    n = _nota(_entrada(serie))
    assert _sub(n, "endividamento").situacao is Situacao.VETO
    r = _vetos(n, serie)
    assert [v.regra for v in r.vetos] == ["divida_liquida_ebitda_max", "regua.endividamento"]


def test_ebitda_negativo_com_divida_e_veto() -> None:
    serie = _serie(ebitda=D(-10))
    n = _nota(_entrada(serie))
    assert _sub(n, "endividamento").situacao is Situacao.VETO
    assert "ebitda_negativo_com_divida" in [v.regra for v in _vetos(n, serie).vetos]


def test_caixa_liquido_com_ebitda_negativo_fica_sem_dado() -> None:
    serie = _serie(ebitda=D(-10), caixa=D(700))
    n = _nota(_entrada(serie))
    assert _sub(n, "endividamento").situacao is Situacao.SEM_DADO
    assert _vetos(n, serie).vetos == ()


def test_banco_ancoras_e_alerta_prudencial() -> None:
    banco = Fundamentos(
        TipoPlano.BANCO, D(500), D(18), D(18), D(100), D(100),
        resultado_bruto=D(200), receita_servicos=D(50), despesas_administrativas=D(100),
    )  # fmt: skip
    entrada = _entrada(
        [banco] * 3,
        prudencial={
            MetricaPrudencial.CARTEIRA_INADIMPLIDA: D(3),
            MetricaPrudencial.CARTEIRA_CREDITO: D(100),
        },
        prudencial_antes=set(MetricaPrudencial),
    )
    n = _nota(entrada, GrupoRubrica.BANCO)
    assert _sub(n, "rentabilidade").nota == D(7)  # ROE 18%
    assert _sub(n, "eficiencia").nota == D(7)  # 100 / 250 = 40%
    capital = _sub(n, "capital")
    assert capital.situacao is Situacao.A_INTERPRETAR
    assert capital.valores == {"indice_basileia": None, "indice_capital_principal": None}
    assert _sub(n, "inadimplencia").valores == {"inadimplida_sobre_carteira": D("0.03")}
    assert n.nota == D(7)
    assert sorted(n.alertas) == [
        "indice_basileia: o conglomerado publicava e não publicou no último trimestre",
        "indice_capital_principal: o conglomerado publicava e não publicou no último trimestre",
    ]


def test_seguradora_sem_regua_de_roe() -> None:
    seg = Fundamentos(TipoPlano.SEGURADORA, D(1000), D(150), D(150), D(1000), D(1000),
                      despesas_seguros=D(700), despesas_administrativas=D(200))  # fmt: skip
    n = _nota(_entrada([seg] * 3), GrupoRubrica.SEGURADORA)
    assert _sub(n, "rentabilidade").situacao is Situacao.SEM_REGUA
    assert _sub(n, "subscricao").nota == D(7)  # 90%
    assert n.nota is None and n.fracao_com_dado == D("0.5")
    assert "rentabilidade sem régua: aguardando decisão do usuário" in n.alertas


def _vetos(
    n: NotaCalculada,
    serie: list[Fundamentos],
    *,
    adtv_brl: Decimal | None = ADTV_LIQUIDO,
    small_cap: bool = False,
    eventos: list[str] | None = None,
    sem_eventos: bool = False,
) -> ResultadoVetos:
    return vetos_deterministicos(
        CONFIG.vetos,
        CONFIG.universo.liquidez,
        nota=n,
        entrada=_entrada(serie),
        adtv_brl=adtv_brl,
        small_cap=small_cap,
        eventos=None if sem_eventos else (eventos or []),
    )


def test_prejuizo_no_limite_passa_e_acima_veta() -> None:
    serie = _serie()
    n = _nota(_entrada(serie))
    dois = [*serie[:-4], *(replace(f, lucro=D(-1)) for f in serie[-2:]), *serie[-4:-2]]
    assert _vetos(n, dois).vetos == ()  # 2 de 4: máximo é 2
    tres = [*serie[:-3], *(replace(f, lucro=D(-1)) for f in serie[-3:])]
    assert [v.regra for v in _vetos(n, tres).vetos] == ["prejuizo_em_anos_recentes"]
    assert "só 2 de 4" in _vetos(n, serie[-2:]).alertas[0]


@pytest.mark.parametrize(
    ("valor", "small", "vetado"),
    [
        (19_999_999, False, True),
        (20_000_000, False, False),
        (3_000_000, True, False),
        (2_999_999, True, True),
    ],
)
def test_liquidez(valor: int, small: bool, vetado: bool) -> None:
    serie = _serie()
    r = _vetos(_nota(_entrada(serie)), serie, adtv_brl=D(valor), small_cap=small)
    assert ([v.regra for v in r.vetos] == ["liquidez"]) is vetado


def test_sem_dado_de_liquidez_e_eventos_vira_alerta() -> None:
    serie = _serie()
    r = _vetos(_nota(_entrada(serie)), serie, adtv_brl=None, sem_eventos=True)
    assert r.vetos == ()
    assert [a.split(" ")[0] for a in r.alertas] == ["liquidez", "eventos"]


def test_evento_desqualificante() -> None:
    serie = _serie()
    n = _nota(_entrada(serie))
    assert [v.regra for v in _vetos(n, serie, eventos=["recuperacao_judicial"]).vetos] == [
        "evento.recuperacao_judicial"
    ]
    with pytest.raises(ValueError, match="fora do config"):
        _vetos(n, serie, eventos=["falencia"])


@pytest.mark.parametrize(
    ("mudanca", "motivo"),
    [
        ({"ebitda": None}, "EBITDA sem dado"),
        ({"divida_bruta": None}, "dívida bruta ou caixa sem dado"),
        ({"caixa": None}, "dívida bruta ou caixa sem dado"),
    ],
)
def test_divida_sem_dado_vira_alerta(mudanca: dict[str, Decimal | None], motivo: str) -> None:
    serie = _serie(**mudanca)
    r = _vetos(_nota(_entrada(serie)), serie)
    assert r.vetos == ()
    assert f"dívida/EBITDA não verificada: {motivo}" in r.alertas


def test_divida_sem_serie_vira_alerta() -> None:
    n = _nota(_entrada([]))
    assert "dívida/EBITDA não verificada: sem DFP" in _vetos(n, []).alertas


def test_caixa_liquido_com_ebitda_negativo_nao_alerta_divida() -> None:
    serie = _serie(ebitda=D(-10), caixa=D(700))
    alertas = _vetos(_nota(_entrada(serie)), serie).alertas
    assert not any("dívida" in a for a in alertas)


def test_ano_faltando_no_meio_falha() -> None:
    with pytest.raises(ValueError, match="ano faltando"):
        EntradaFundamentalista(_serie()[:3], [2020, 2021, 2023])
    with pytest.raises(ValueError, match="3 DFPs para 2 anos"):
        EntradaFundamentalista(_serie()[:3], [2020, 2021])


def test_ultimo_dfp_velho_alerta() -> None:
    serie = _serie()
    velho = EntradaFundamentalista(serie, list(range(2019, 2025)), ano_esperado=2025)
    assert "último DFP é de 2024, esperado 2025" in _nota(velho).alertas
    em_dia = EntradaFundamentalista(serie, list(range(2020, 2026)), ano_esperado=2025)
    assert not any("último DFP" in a for a in _nota(em_dia).alertas)
    vazia = EntradaFundamentalista([], [], ano_esperado=2025)
    assert "último DFP é de nenhum ano, esperado 2025" in _nota(vazia).alertas
