"""Mapa de contas com valores reais do DFP 2025 (R$ milhões; a fonte guarda em R$)."""

from datetime import date
from decimal import Decimal

import pytest

from trader_ai.calculo.contas import ContaAusente, GrupoRubrica, TipoPlano, grupo_rubrica, mapear
from trader_ai.interfaces import LinhaDemonstrativo

REF, INI = date(2025, 12, 31), date(2025, 1, 1)


def _l(dem: str, conta: str, descricao: str, valor: str) -> LinhaDemonstrativo:
    inicio = REF if dem.startswith("BP") else INI
    return LinhaDemonstrativo(
        "x", "1", REF, inicio, dem, True, conta, descricao, Decimal(valor), 1, "cvm"
    )


# WEG (84.429.695/0001-11), DFP 2025 consolidado
WEG = [
    _l("DRE", "3.01", "Receita de Venda de Bens e/ou Serviços", "40804.11"),
    _l("DRE", "3.05", "Resultado Antes do Resultado Financeiro e dos Tributos", "7998.741"),
    _l("DRE", "3.11", "Lucro/Prejuízo Consolidado do Período", "6775.958"),
    _l("DRE", "3.11.01", "Atribuído a Sócios da Empresa Controladora", "6376.2"),
    _l("DRE", "3.11.02", "Atribuído a Sócios Não Controladores", "399.758"),
    _l("DVA", "7.04.01", "Depreciação, Amortização e Exaustão", "-1001.296"),
    _l("BPA", "1.01.01", "Caixa e Equivalentes de Caixa", "6296.498"),
    _l("BPA", "1.01.02", "Aplicações Financeiras", "983.367"),
    _l("BPP", "2.01.04", "Empréstimos e Financiamentos", "3549.314"),
    _l("BPP", "2.02.01", "Empréstimos e Financiamentos", "1041.508"),
    _l("BPP", "2.03", "Patrimônio Líquido Consolidado", "18553.364"),
    _l("BPP", "2.03.09", "Participação dos Acionistas Não Controladores", "1136.164"),
    _l("DFC_MI", "6.01", "Caixa Líquido Atividades Operacionais", "6451.033"),
    _l("DFC_MI", "6.02.02", "Imobilizado", "-2563.45"),
    _l("DFC_MI", "6.02.02.01", "Imobilizado - máquinas (neto: não soma de novo)", "-100"),
    _l("DFC_MI", "6.02.03", "Intangível", "-127.871"),
    _l("DFC_MI", "6.02.04", "Recebimento na venda de Ativo Imobilizado e Intangível", "49.783"),
    _l("DFC_MI", "6.02.05", "Aplicações financeiras", "-500"),
]


def test_plano_geral() -> None:
    f = mapear(WEG)
    assert f.tipo is TipoPlano.GERAL
    assert f.receita == Decimal("40804.11")
    assert f.lucro == Decimal("6376.2")  # só dos controladores
    assert f.ebit == Decimal("7998.741")
    assert f.ebitda == Decimal("9000.037")  # EBIT + |D&A|
    assert f.divida_bruta == Decimal("4590.822")
    assert f.caixa == Decimal("7279.865")
    assert f.fco == Decimal("6451.033")
    assert f.capex == Decimal("2691.321")  # compras de imobilizado + intangível
    assert f.patrimonio_liquido == Decimal("17417.200")  # sem os não controladores


def test_banco_em_ifrs_lucro_na_3_09_e_pl_na_2_08() -> None:
    # Itaú Unibanco Holding, DFP 2025
    f = mapear(
        [
            _l("DRE", "3.01", "Receitas da Intermediação Financeira", "387118"),
            _l("DRE", "3.02.02", "(Perda) de Crédito Esperada com Operações de Crédito", "-32617"),
            _l("DRE", "3.02.03", "(Perda) de Crédito Esperada com demais Ativos", "3784"),
            _l("DRE", "3.03", "Resultado Bruto Intermediação Financeira", "138947"),
            _l("DRE", "3.04.01", "Receitas de Prestação de Serviços", "0"),
            _l("DRE", "3.04.03", "Outras Despesas Administrativas", "-79176"),
            _l("DRE", "3.04.04", "Despesas Tributárias", "-10938"),
            _l("DRE", "3.05", "Resultado Antes dos Tributos sobre o Lucro", "50250"),
            _l("DRE", "3.09", "Lucro/Prejuízo Consolidado do Período", "45849"),
            _l("DRE", "3.09.01", "Atribuído a Sócios da Empresa Controladora", "44857"),
            _l("DRE", "3.09.02", "Atribuído a Sócios Não Controladores", "992"),
            _l("DRE", "3.99", "Lucro por Ação - (R$ / Ação)", "0"),
            _l("BPP", "2.03", "Provisões", "999"),
            _l("BPP", "2.08", "Patrimônio Líquido Consolidado", "214000"),
            _l("BPP", "2.08.09", "Participação dos Acionistas Não Controladores", "9499"),
        ]
    )
    assert (f.tipo, f.receita, f.lucro, f.patrimonio_liquido) == (
        TipoPlano.BANCO,
        Decimal(387118),
        Decimal(44857),
        Decimal(204501),
    )
    assert (f.ebit, f.ebitda, f.divida_bruta, f.caixa, f.fco, f.capex) == (None,) * 6
    assert f.resultado_bruto == Decimal(167780)  # PDD (-28.833) devolvida: "antes da PDD"
    # serviços = 0: o Itaú não separa a linha -> sem dado (eficiência None, não inventada)
    assert (f.receita_servicos, f.despesas_administrativas) == (None, Decimal(79176))
    assert f.patrimonio_liquido_total == Decimal(214000)


def test_seguradora_e_individual_sem_minoritarios() -> None:
    f = mapear(
        [
            _l("DRE", "3.01", "Receitas das Atividades Seguradoras/Resseguradoras", "10"),
            _l("DRE", "3.11", "Lucro/Prejuízo do Período", "2"),
            _l("BPP", "2.03", "Patrimônio Líquido", "20"),
        ]
    )
    assert (f.tipo, f.lucro, f.patrimonio_liquido) == (
        TipoPlano.SEGURADORA,
        Decimal(2),
        Decimal(20),
    )


def test_sem_dva_nem_dfc_fica_none_e_nao_inventa() -> None:
    sem = [x for x in WEG if x.demonstrativo not in ("DVA", "DFC_MI")]
    f = mapear(sem)
    assert (f.ebitda, f.fco, f.capex) == (None, None, None)


def test_dfc_metodo_direto() -> None:
    f = mapear(
        [
            *(x for x in WEG if x.demonstrativo != "DFC_MI"),
            _l("DFC_MD", "6.01", "Caixa Líquido Atividades Operacionais", "7"),
        ]
    )
    assert f.fco == 7


@pytest.mark.parametrize(
    ("linhas", "erro"),
    [
        ([x for x in WEG if x.conta != "3.01"], "DRE 3.01"),
        ([x for x in WEG if x.conta != "3.05"], "DRE 3.05"),
        ([x for x in WEG if not x.conta.startswith("2.03")], "patrimônio líquido"),
        ([x for x in WEG if not x.conta.startswith("3.11")], "lucro do período"),
    ],
)
def test_conta_obrigatoria_ausente(linhas: list[LinhaDemonstrativo], erro: str) -> None:
    with pytest.raises(ContaAusente, match=erro):
        mapear(linhas)


def test_misturar_periodos_e_erro() -> None:
    with pytest.raises(ValueError, match="repetida"):
        mapear([*WEG, WEG[0]])


def _com_investimentos(*contas: tuple[str, str]) -> list[LinhaDemonstrativo]:
    sem_dfc = [x for x in WEG if not x.conta.startswith("6.02")]
    return [*sem_dfc, *(_l("DFC_MI", f"6.02.{i:02}", d, v) for i, (d, v) in enumerate(contas, 1))]


def test_capex_de_concessionaria_e_linha_liquida() -> None:
    """Regressão (code review): concessionárias ficavam com capex 0; "(aquisição) alienação"
    era descartada por conter "alienação"."""
    f = mapear(
        _com_investimentos(
            ("Concessão serviço público (ativo contratual)", "-900"),
            ("Adições aos ativos da concessão", "-50"),
            ("(Aquisição) alienação de imobilizado de uso", "-30"),
            ("Propriedade para investimento", "-15"),
            ("Adições de ativos biológicos", "-5"),
            ("Aplicação de títulos e valores mobiliários", "-1000"),
            ("Aplicação em debêntures de infraestrutura", "-2000"),
        )
    )
    assert f.capex == Decimal(1000)


def test_capex_sem_conta_reconhecida_e_none_e_nao_zero() -> None:
    f = mapear(_com_investimentos(("Aplicações financeiras", "-10"), ("Outros", "-1")))
    assert f.capex is None


def test_divisao_do_lucro_zerada_usa_o_total() -> None:
    """Regressão: IRB 2025 traz total 390,9 e controladora 0 / não controladores 0."""
    f = mapear(
        [
            _l("DRE", "3.01", "Receitas das Atividades Seguradoras/Resseguradoras", "5211.349"),
            _l("DRE", "3.02", "Despesas da Atividade Seguradora/Resseguradora", "-4632.662"),
            _l("DRE", "3.04", "Despesas Administrativas", "-29.559"),
            _l("DRE", "3.13", "Lucro/Prejuízo Consolidado do Período", "390.945"),
            _l("DRE", "3.13.01", "Atribuído a Sócios da Empresa Controladora", "0"),
            _l("DRE", "3.13.02", "Atribuído a Sócios Não Controladores", "0"),
            _l("BPP", "2.03", "Patrimônio Líquido", "5282.7"),
        ]
    )
    assert f.lucro == Decimal("390.945")
    assert (f.despesas_seguros, f.despesas_administrativas) == (
        Decimal("4632.662"),
        Decimal("29.559"),
    )


def test_despesa_financeira_sem_variacao_cambial() -> None:
    """Regressão: Petrobras 2025, 3.06.02 = -3.315 porque soma +20.749 de câmbio a -24.064."""
    f = mapear(
        [
            *WEG,
            _l("DRE", "3.06.02", "Despesas Financeiras", "-3315"),
            _l("DRE", "3.06.02.01", "Despesas financeiras", "-24064"),
            _l("DRE", "3.06.02.02", "Variações monetárias e cambiais, líquidas", "20749"),
        ]
    )
    assert f.despesa_financeira == Decimal(24064)
    sem_filhos = mapear([*WEG, _l("DRE", "3.06.02", "Despesas Financeiras", "-500")])
    assert sem_filhos.despesa_financeira == Decimal(500)


def _lucro(total: str, controladora: str, minoritarios: str) -> list[LinhaDemonstrativo]:
    sem_lucro = [x for x in WEG if not x.conta.startswith("3.11")]
    return [
        *sem_lucro,
        _l("DRE", "3.11", "Lucro/Prejuízo Consolidado do Período", total),
        _l("DRE", "3.11.01", "Atribuído a Sócios da Empresa Controladora", controladora),
        _l("DRE", "3.11.02", "Atribuído a Sócios Não Controladores", minoritarios),
    ]


def test_divisao_com_sinal_invertido_e_arredondamento_usa_controladora() -> None:
    """Regressão (code review): 73.178.600/0001-18 em 2025 traz os não controladores com o sinal
    trocado; antes caía no total e inflava o lucro em 19%."""
    assert mapear(_lucro("2395800000", "2006800000", "-389000000")).lucro == Decimal(2006800000)
    assert mapear(_lucro("1000000", "900000", "99000")).lucro == Decimal(900000)  # R$ 1 mil
    # 0,35% do total (84.683.374/0001-49 em 2025): arredondamento, vale a controladora
    assert mapear(_lucro("-654552000", "-656815000", "0")).lucro == Decimal(-656815000)
    with pytest.raises(ContaAusente):  # 6% (08.262.121/0001-13): quebra
        mapear(_lucro("171109000", "161071000", "0"))


def test_divisao_que_nao_fecha_falha_alto() -> None:
    """61.080.313/0001-91 em 2025: total -4.343 mi e controladora +4.312 mi."""
    with pytest.raises(ContaAusente, match="não fecha"):
        mapear(_lucro("-4343000000", "4312000000", "0"))


def _financeiro(*filhos: tuple[str, str], total: str) -> Decimal | None:
    linhas = [_l("DRE", "3.06.02", "Despesas Financeiras", total)]
    linhas += [_l("DRE", f"3.06.02.{i:02}", d, v) for i, (d, v) in enumerate(filhos, 1)]
    return mapear([*WEG, *linhas]).despesa_financeira


def test_despesa_financeira_cambio_e_monetaria() -> None:
    """Regressão (code review): variação monetária de dívida em IPCA é custo e fica; câmbio sai;
    mista sai só quando é ganho; 3.06.02 positiva (ganho) não vira despesa."""
    assert _financeiro(("Variação cambial passiva", "-50"), ("Juros", "-100"), total="-150") == 100
    assert (
        _financeiro(("Variação monetária sobre dívidas", "-30"), ("Juros", "-100"), total="-130")
        == 130
    )
    assert (
        _financeiro(("Variações monetárias e cambiais", "-20"), ("Juros", "-100"), total="-120")
        == 120
    )
    assert _financeiro(total="10") == -10  # ganho: a cobertura vira None
    assert _financeiro(("Juros", "-100"), total="-130") == 130  # sobra sem subconta fica


def test_pdd_abreviada() -> None:
    """Regressão (code review): ABC Brasil usa "Prov p/ cred liq duvidosa"."""
    f = mapear(
        [
            _l("DRE", "3.01", "Receitas da Intermediação Financeira", "1000"),
            _l("DRE", "3.02.03", "Prov p/ cred liq duvidosa", "-400"),
            _l("DRE", "3.03", "Resultado Bruto Intermediação Financeira", "300"),
            _l("DRE", "3.09", "Lucro/Prejuízo Consolidado do Período", "50"),
            _l("BPP", "2.08", "Patrimônio Líquido Consolidado", "500"),
        ]
    )
    assert f.resultado_bruto == Decimal(700)


def test_controladora_nao_reconhecida_falha_alto() -> None:
    """Code review: sem a parte da controladora e com não controladores != 0, o total inflaria
    o lucro dos controladores."""
    sem_lucro = [x for x in WEG if not x.conta.startswith("3.11")]
    with pytest.raises(ContaAusente, match="sem a parte da controladora"):
        mapear(
            [
                *sem_lucro,
                _l("DRE", "3.11", "Lucro/Prejuízo Consolidado do Período", "100"),
                _l("DRE", "3.11.01", "Atribuído a Acionistas Controladores", "90"),
                _l("DRE", "3.11.02", "Atribuído a Sócios Não Controladores", "10"),
            ]
        )


def test_pdd_nao_pega_provenientes() -> None:
    base = [
        _l("DRE", "3.01", "Receitas da Intermediação Financeira", "1000"),
        _l("DRE", "3.03", "Resultado Bruto Intermediação Financeira", "300"),
        _l("DRE", "3.09", "Lucro/Prejuízo Consolidado do Período", "50"),
        _l("BPP", "2.08", "Patrimônio Líquido Consolidado", "500"),
    ]
    f = mapear([*base, _l("DRE", "3.02.04", "Despesas provenientes de cessão de créditos", "-80")])
    assert f.resultado_bruto == Decimal(300)


def test_arrendamento_em_outras_obrigacoes_entra_na_divida() -> None:
    """Decisão do usuário (IFRS 16): arrendamento é dívida. Magazine Luiza 2025: 0,454 + 3,130 bi em
    "Outras obrigações" (R$ milhões aqui); só o nó mais alto que casa conta (sem pai + filho)."""
    f = mapear(
        [
            *WEG,
            _l("BPP", "2.01.05.02.06", "Arrendamento Mercantil", "453.895"),
            _l("BPP", "2.02.02.02.04", "Arrendamento Mercantil", "3129.977"),
            _l("BPP", "2.02.02.02.04.01", "Arrendamento Mercantil - lojas", "3000"),
            _l("BPP", "2.02.02.02.09", "Fornecedores", "999"),
        ]
    )
    assert f.divida_bruta == Decimal("4590.822") + Decimal("453.895") + Decimal("3129.977")


def test_arrendamento_ja_em_emprestimos_nao_conta_duas_vezes() -> None:
    """Petrobras usa a conta fixa 2.02.01.03 "Financiamento por Arrendamento", dentro de 2.02.01."""
    f = mapear([*WEG, _l("BPP", "2.02.01.03", "Financiamento por Arrendamento", "500")])
    assert f.divida_bruta == Decimal("4590.822")


@pytest.mark.parametrize(
    ("linhas_dre", "setor", "grupo"),
    [
        # Porto Seguro 2025: plano geral, receita de seguro em 3.01.07
        (
            [
                ("3.01", "Receita de Venda de Bens e/ou Serviços", "40883"),
                ("3.01.03", "Receitas de operações de crédito", "4702"),
                ("3.01.07", "Receita de Seguro", "32642"),
            ],
            "Seguradoras e Corretoras",
            GrupoRubrica.SEGURADORA,
        ),
        # Caixa Seguridade: holding, receita 0, lucro por equivalência
        (
            [("3.01", "Receita de Venda de Bens e/ou Serviços", "0")],
            "Emp. Adm. Part. - Seguradoras e Corretoras",
            GrupoRubrica.SEGURADORA,
        ),
        # Wiz: corretora, receita de serviços -> régua de indústria
        (
            [("3.01", "Receita de Venda de Bens e/ou Serviços", "1383")],
            "Seguradoras e Corretoras",
            GrupoRubrica.NAO_FINANCEIRA,
        ),
        # BB Seguridade: layout de seguradora decide sozinho
        (
            [("3.01", "Receitas das Atividades Seguradoras/Resseguradoras", "0")],
            "Emp. Adm. Part. - Seguradoras e Corretoras",
            GrupoRubrica.SEGURADORA,
        ),
        # sem cadastro: só o layout
        (
            [("3.01", "Receita de Venda de Bens e/ou Serviços", "0")],
            None,
            GrupoRubrica.NAO_FINANCEIRA,
        ),
    ],
)
def test_grupo_rubrica_pelo_setor_da_cvm(
    linhas_dre: list[tuple[str, str, str]], setor: str | None, grupo: GrupoRubrica
) -> None:
    base = [x for x in WEG if not (x.demonstrativo == "DRE" and x.conta.startswith("3.01"))]
    f = mapear([*base, *(_l("DRE", c, d, v) for c, d, v in linhas_dre)])
    assert grupo_rubrica(f, setor) is grupo


def test_arrendamento_pago_sai_do_financiamento_da_mesma_dfc() -> None:
    f = mapear(
        [
            *WEG,
            _l("DFC_MI", "6.03.01", "Captação de empréstimos", "6248"),
            _l("DFC_MI", "6.03.07", "Pagamento de arrendamentos", "-300"),
            _l("DFC_MI", "6.03.08", "Captação via arrendamento", "50"),  # entrada: fora
            _l("DFC_MI", "6.03.08.01", "Pagamento de arrendamento - lojas", "-20"),  # subnível
            _l("DFC_MD", "6.03.01", "Pagamento de arrendamentos", "-999"),  # outra DFC
        ]
    )
    assert f.arrendamento_pago == Decimal(300)
    sem_fco = [x for x in WEG if x.demonstrativo != "DFC_MI"]
    assert mapear(sem_fco).arrendamento_pago is None


def test_documento_que_mistura_consolidado_e_individual_e_recusado() -> None:
    from dataclasses import replace

    with pytest.raises(ValueError, match="consolidado e individual"):
        mapear([*WEG[:-1], replace(WEG[-1], consolidado=False)])


def test_receita_seguros_nao_casa_corretagem() -> None:
    base = [x for x in WEG if not (x.demonstrativo == "DRE" and x.conta.startswith("3.01"))]
    f = mapear(
        [
            *base,
            _l("DRE", "3.01", "Receita de Venda de Bens e/ou Serviços", "1000"),
            _l("DRE", "3.01.01", "Receita de corretagem de seguros", "900"),
            _l("DRE", "3.01.02", "Prêmios de seguros emitidos", "100"),
        ]
    )
    assert f.receita_seguros == Decimal(100)


def _financiamento(*filhos: tuple[str, str]) -> Decimal | None:
    total = _l("DFC_MI", "6.03", "Caixa Líquido Atividades de Financiamento", "-1")
    linhas = [_l("DFC_MI", f"6.03.{i:02}", d, v) for i, (d, v) in enumerate(filhos, start=1)]
    return mapear([*WEG, total, *linhas]).dividendos_pagos


def test_dividendos_e_jcp_em_linhas_separadas_sem_nao_controladores() -> None:
    # Petrobras / BB 2025 (R$ mil): a linha dos não controladores fica de fora
    assert _financiamento(
        ("Dividendos pagos a acionistas da Petrobras", "-45205000"),
        ("Juros sobre o capital próprio pagos", "-500"),
        ("Dividendos pagos a acionistas não controladores", "-233000"),
        ("Dividendos ou juros sobre o capital próprio pagos aos acionistas controladores", "-7"),
        ("Pagamento de juros sobre empréstimos", "-9999"),  # juros de dívida: não é provento
        ("Dividendos pagos a controladores e não controladores", "-1000"),  # mista: fica
        ("Captação de empréstimos", "5000"),
    ) == Decimal(45206507)


def test_linha_unica_de_dividendos_e_jcp() -> None:
    assert _financiamento(("Pgto de Dividendos/Juros s/ Capital Próprio", "-5384769")) == Decimal(
        5384769
    )  # WEG 2025
    assert _financiamento(("Dividendos e JSCP pagos", "-3")) == Decimal(3)


def test_dividendos_recebidos_e_entradas_sao_ignorados() -> None:
    assert _financiamento(
        ("Dividendos recebidos", "-50"),  # recebido lançado no financiamento
        ("Dividendos pagos", "20"),  # sinal positivo: não é saída
        ("Pagamento de principal e dividendos sobre obrig. com investidores", "-8"),
        ("Pagamento de dividendos", "-1"),
    ) == Decimal(1)


def test_sem_linha_de_dividendos_e_zero_sem_detalhe_ou_sem_dfc_e_none() -> None:
    assert _financiamento(("Captação de empréstimos", "10")) == 0
    assert mapear(WEG).dividendos_pagos is None  # DFC sem a linha 6.03: não detalha
    # Santander 2025: DFC só com o total de 6.03, sem detalhar -> não dá para dizer que pagou 0
    assert _financiamento() is None
    sem_dfc = [x for x in WEG if x.demonstrativo != "DFC_MI"]
    assert mapear(sem_dfc).dividendos_pagos is None


def test_banco_tambem_tem_dividendos_pagos() -> None:
    f = mapear(
        [
            _l("DRE", "3.01", "Receitas da Intermediação Financeira", "387118"),
            _l("DRE", "3.03", "Resultado Bruto Intermediação Financeira", "138947"),
            _l("DRE", "3.09", "Lucro/Prejuízo Consolidado do Período", "45849"),
            _l("BPP", "2.08", "Patrimônio Líquido Consolidado", "214000"),
            _l("DFC_MI", "6.01", "Caixa Líquido Atividades Operacionais", "7069"),
            _l(
                "DFC_MI",
                "6.02.01",
                "Div / Juros s/ o Capital Próprio Recebidos de Coligadas",
                "450",
            ),
            _l("DFC_MI", "6.03", "Caixa Líquido Atividades de Financiamento", "-21698"),
            _l(
                "DFC_MI",
                "6.03.07",
                "Dividendos / Juros sobre o Capital Próprio Pagos a Acionistas não Controladores",
                "-633",
            ),
            _l("DFC_MI", "6.03.08", "Dividendos / Juros sobre o Capital Próprio Pagos", "-48299"),
        ]
    )
    assert (f.tipo, f.dividendos_pagos) == (TipoPlano.BANCO, Decimal(48299))  # Itaú 2025


@pytest.mark.parametrize(
    "descricao",
    [
        "Dividendos pagos a minoritários",  # MYPK3 2025
        "Dividendos (Controladas) pagos a minoritários",  # MBRF3 2020/21
        "Pagamento de custos de estruturação da divida",  # DIRR3 2025
        "Dividendos a Pagar",  # TEND3 ITR 2026
    ],
)
def test_linhas_reais_que_nao_sao_dividendos_da_controladora(descricao: str) -> None:
    assert _financiamento((descricao, "-100"), ("Dividendos pagos", "-1")) == Decimal(1)
