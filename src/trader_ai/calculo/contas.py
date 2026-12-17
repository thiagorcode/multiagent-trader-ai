"""Mapa de contas: das linhas brutas da CVM para os fundamentos usados nos indicadores.

Entrada: as linhas de UM documento e UM período (balanço na data + DRE/DFC/DVA do período).
Contas do plano padrão da CVM (ST_CONTA_FIXA = S, conferido no DFP 2025), plano "geral":
- receita 3.01; EBIT 3.05;
- lucro: conta de 1º nível "Lucro/Prejuízo ... do Período" (3.11 no plano geral, 3.09 nos bancos
  em IFRS), a parte "Atribuído a Sócios da Empresa Controladora" quando existir;
- D&A: DVA 7.04.01 (vem negativa) -> EBITDA = EBIT + |D&A|;
- dívida bruta: empréstimos e financiamentos circulante 2.01.04 + não circulante 2.02.01 +
  arrendamento lançado em "Outras obrigações" (IFRS 16: arrendamento é dívida);
- caixa: 1.01.01 (caixa e equivalentes) + 1.01.02 (aplicações financeiras);
- FCO: 6.01 (DFC método indireto ou direto); arrendamento pago: saídas em 6.03.XX com "arrend"
  (IFRS 16 joga o aluguel para o financiamento; com arrendamento como dívida, o FCO o desconta);
- capex: soma das saídas (valor < 0) em 6.02.XX que falam de imobilizado, intangível, ativo
  contratual/da concessão (energia, saneamento), infraestrutura, propriedade para investimento
  (shoppings) ou ativo biológico (agro). Conta livre: o nome varia por empresa. Linhas líquidas
  "(aquisição) alienação" entram pelo saldo; "imobilizado e investimentos" entra inteira.
  Nenhuma conta reconhecida -> None (sem dado), nunca 0;
- PL dos controladores: conta 2.0X "Patrimônio Líquido..." menos o filho "Não Controladores";
- dividendos pagos (todos os planos, inclusive bancos): soma das saídas (valor < 0) em 6.03.XX que
  falam de dividendos ou JCP, na mesma DFC do FCO. Fora: recebidos, os pagos a não controladores
  (o valuation olha o acionista da controladora, como o lucro; linha mista "controladores e não
  controladores" fica dentro, não dá para separar; "minoritários" = não controladores) e
  "principal e dividendos sobre obrigações com investidores" (passivo, não provento). 0 = a DFC
  detalha o financiamento e não tem a linha; None = sem DFC, sem a linha 6.03, ou 6.03 sem
  nenhuma linha filha (Santander 2025: só o total, não é "não pagou").
Lucro e PL são achados pela descrição porque o código muda entre os planos.
Bancos (3.01 "Intermediação Financeira") e seguradoras (3.01 "Seguradoras") usam outro plano:
EBIT, EBITDA, dívida, caixa, FCO e capex não têm o mesmo sentido e ficam None; o PL é achado
pela descrição (2.05, 2.07 ou 2.08 nesses planos).
"""

import re
from collections.abc import Iterable
from dataclasses import dataclass, replace
from decimal import Decimal
from enum import StrEnum

from trader_ai.interfaces import LinhaDemonstrativo


class TipoPlano(StrEnum):
    GERAL = "geral"
    BANCO = "banco"
    SEGURADORA = "seguradora"


class GrupoRubrica(StrEnum):
    """Qual régua do agente Fundamentalista se aplica (chaves de rubricas_agentes.yaml)."""

    NAO_FINANCEIRA = "empresas_nao_financeiras"
    BANCO = "bancos"
    SEGURADORA = "seguradoras"


@dataclass(frozen=True, slots=True)
class Fundamentos:
    """Valores em R$. Despesas vêm positivas (módulo); o resto com o sinal do demonstrativo.
    None = não se aplica ao plano ou a empresa não publicou: nunca é zero inventado."""

    tipo: TipoPlano  # layout do plano de contas (como ler), não o setor da empresa
    receita: Decimal
    lucro: Decimal  # dos controladores
    lucro_total: Decimal  # consolidado (mesma base do FCO)
    patrimonio_liquido: Decimal  # dos controladores
    patrimonio_liquido_total: Decimal  # com não controladores (capital investido no ROIC)
    consolidado: bool = True  # False = demonstrativo individual (empresa sem consolidado)
    resultado_bruto: Decimal | None = None  # banco: da intermediação, antes da PDD
    ebit: Decimal | None = None
    ebitda: Decimal | None = None
    despesa_financeira: Decimal | None = None  # custo da dívida; <= 0 = ganho financeiro
    lucro_antes_ir: Decimal | None = None
    ir: Decimal | None = None  # negativo = despesa de IR/CS
    divida_bruta: Decimal | None = None
    caixa: Decimal | None = None
    fco: Decimal | None = None
    capex: Decimal | None = None  # positivo = dinheiro investido
    receita_seguros: Decimal | None = None  # plano geral: 3.01.XX de prêmios/receita de seguro
    arrendamento_pago: Decimal | None = None  # positivo; 0 = DFC sem linha de arrendamento
    dividendos_pagos: Decimal | None = None  # positivo: dividendos + JCP pagos aos acionistas
    receita_servicos: Decimal | None = None  # banco
    despesas_administrativas: Decimal | None = None  # banco (pessoal + administrativas), seguradora
    despesas_seguros: Decimal | None = None  # seguradora: despesas da atividade seguradora


class ContaAusente(ValueError):
    """Falta uma conta obrigatória do plano padrão: o documento não serve para os indicadores."""


_CAPEX = re.compile(
    r"imobiliz|intang|ativos? (contratua|de contrato)|ativos? da concess|concess[ãa]o (de )?servi"
    r"|infraestrutura|propriedades? (para|de) investimento|biol[óo]gic|ativos? fixos?",
    re.IGNORECASE,
)
# "infraestrutura" e "investimento" também aparecem em aplicações financeiras (debêntures de
# infraestrutura, títulos): essas nunca são capex.
_APLICACAO = re.compile(r"deb[êe]nture|t[íi]tulos|aplica[çc][ãõ][oe]s? financeira", re.IGNORECASE)
_PL = re.compile(r"^patrim[ôo]nio l[íi]quido", re.IGNORECASE)
_MINORITARIOS = re.compile(r"n[ãa]o controladores", re.IGNORECASE)
_LUCRO = re.compile(r"^lucro.*per[íi]odo", re.IGNORECASE)
_CONTROLADORA = re.compile(r"controladora", re.IGNORECASE)
# Fechamento da divisão do lucro: R$ 2 mil (arredondamento de R$ 1 mil por parcela) ou 0,5% do
# total, o que for maior. Em 2025 as diferenças de arredondamento iam de 0,01% a 0,35%; as quebras
# reais (sinal trocado, sinais opostos) passam de 6%. 0,5% do lucro não muda nenhum indicador.
TOLERANCIA_ABSOLUTA = Decimal(2000)
TOLERANCIA_RELATIVA = Decimal("0.005")
_BRUTO = re.compile(r"^resultado bruto", re.IGNORECASE)
_SERVICOS = re.compile(r"presta[çc][ãa]o de servi", re.IGNORECASE)
_ADMINISTRATIVAS = re.compile(r"pessoal|administrativ", re.IGNORECASE)
# PDD dentro das despesas de intermediação (layout IFRS, ex.: Itaú): volta para o resultado bruto,
# que fica "antes da PDD" em todos os bancos (no outro layout a PDD já vem depois, em 3.04).
_PDD = re.compile(r"(perda|\bprov(is|\b)).*cr[ée]d|liq.*duvidosa", re.IGNORECASE)
_CAMBIAL = re.compile(r"cambia", re.IGNORECASE)
_ARRENDAMENTO = re.compile(r"arrend", re.IGNORECASE)
# "Receita de Seguro", "Prêmios de seguros emitidos" (Porto); não casa "corretagem de seguros"
_RECEITA_SEGUROS = re.compile(r"^(pr[êe]mios?|receitas? (de|com) seguros?)", re.IGNORECASE)
_SETOR_SEGUROS = re.compile(r"seguradoras", re.IGNORECASE)
_MONETARIA = re.compile(r"monet[áa]ri", re.IGNORECASE)
# "Div / Juros s/ o Capital Próprio" (Itaú), "Dividendos/JCP", "JSCP"
_DIVIDENDOS = re.compile(r"divid|\bdiv\b|capital pr[óo]prio|\bjs?cp\b", re.IGNORECASE)
# "dívida" casa "divid" (DIRR3: "custos de estruturação da divida"); "a pagar" é provisão
# (TEND3 ITR 2026: "Dividendos a Pagar"), não caixa pago
_NAO_PROVENTO = re.compile(r"receb|principal e divid|\bd[íi]vidas?\b|a pagar", re.IGNORECASE)
_SO_NAO_CONTROLADORES = re.compile(r"n[ãa]o[- ]controlador|minorit", re.IGNORECASE)
# "controladores e não controladores": linha mista, fica (não dá para separar)
_CONTROLADORES = re.compile(r"(?<!n[ãa]o[- ])controlador", re.IGNORECASE)


def mapear(linhas: Iterable[LinhaDemonstrativo]) -> Fundamentos:
    contas: dict[tuple[str, str], LinhaDemonstrativo] = {}
    for linha in linhas:
        chave = (linha.demonstrativo, linha.conta)
        if chave in contas:
            raise ValueError(f"conta {chave} repetida: misturou documentos ou períodos?")
        contas[chave] = linha

    def valor(demonstrativo: str, conta: str) -> Decimal | None:
        linha = contas.get((demonstrativo, conta))
        return linha.valor if linha else None

    def obrigatoria(demonstrativo: str, conta: str) -> Decimal:
        v = valor(demonstrativo, conta)
        if v is None:
            raise ContaAusente(f"{demonstrativo} {conta}")
        return v

    def soma(*itens: Decimal | None) -> Decimal | None:
        total = Decimal(0)
        for v in itens:
            if v is None:
                return None
            total += v
        return total

    bases = {x.consolidado for x in contas.values()}
    if len(bases) > 1:
        raise ValueError("documento mistura demonstrativo consolidado e individual")
    receita = contas.get(("DRE", "3.01"))
    if receita is None:
        raise ContaAusente("DRE 3.01")
    tipo = _tipo(receita.descricao)
    lucro = _controladores(
        contas.values(), "DRE", "lucro do período", _LUCRO, _CONTROLADORA, menos=False
    )
    pl_total = _nivel1(contas.values(), "BPP", "patrimônio líquido", _PL).valor
    lucro_total = _nivel1(contas.values(), "DRE", "lucro do período", _LUCRO).valor
    pl = _controladores(
        contas.values(), "BPP", "patrimônio líquido", _PL, _MINORITARIOS, menos=True
    )
    dfc = "DFC_MI" if ("DFC_MI", "6.01") in contas else "DFC_MD"
    base = Fundamentos(
        tipo,
        receita.valor,
        lucro,
        lucro_total,
        pl,
        pl_total,
        consolidado=bases.pop(),
        dividendos_pagos=_dividendos_pagos([x for x in contas.values() if x.demonstrativo == dfc]),
    )

    if tipo is TipoPlano.BANCO:
        # os códigos de 3.04.XX mudam entre os layouts de banco: só a descrição é estável
        outras = [x for x in contas.values() if re.fullmatch(r"3\.04\.\d+", x.conta)]
        adm = sum(
            (abs(x.valor) for x in outras if _ADMINISTRATIVAS.search(x.descricao)), Decimal(0)
        )
        servicos = sum((x.valor for x in outras if _SERVICOS.search(x.descricao)), Decimal(0))
        return replace(
            base,
            resultado_bruto=_nivel1(contas.values(), "DRE", "resultado bruto", _BRUTO).valor
            - sum(
                (
                    x.valor
                    for x in contas.values()
                    if re.fullmatch(r"3\.02\.\d+", x.conta) and _PDD.search(x.descricao)
                ),
                Decimal(0),
            ),
            # 0 = o banco não separa a linha (Itaú e Santander põem tudo em "outras"): sem dado,
            # senão a eficiência sai inventada (Santander 101%, bancos só individuais 1%)
            receita_servicos=servicos or None,
            despesas_administrativas=adm or None,
        )
    if tipo is TipoPlano.SEGURADORA:
        return replace(
            base,
            resultado_bruto=valor("DRE", "3.03"),
            despesas_seguros=_modulo(valor("DRE", "3.02")),
            despesas_administrativas=_modulo(valor("DRE", "3.04")),
        )

    ebit = obrigatoria("DRE", "3.05")
    depreciacao = valor("DVA", "7.04.01")
    fco = valor(dfc, "6.01")
    return replace(
        base,
        resultado_bruto=valor("DRE", "3.03"),
        ebit=ebit,
        ebitda=None if depreciacao is None else ebit + abs(depreciacao),
        despesa_financeira=_despesa_financeira(contas.values()),
        lucro_antes_ir=valor("DRE", "3.07"),
        ir=valor("DRE", "3.08"),
        divida_bruta=_somar(
            soma(valor("BPP", "2.01.04"), valor("BPP", "2.02.01")),
            _arrendamentos_fora_de_emprestimos(contas.values()),
        ),
        caixa=soma(valor("BPA", "1.01.01"), valor("BPA", "1.01.02")),
        fco=fco,
        capex=_capex(contas.values()),
        receita_seguros=sum(
            (
                x.valor
                for x in contas.values()
                if x.demonstrativo == "DRE"
                and re.fullmatch(r"3\.01\.\d+", x.conta)
                and _RECEITA_SEGUROS.search(x.descricao)
            ),
            Decimal(0),
        ),
        arrendamento_pago=None
        if fco is None
        else -sum(
            (
                x.valor
                for x in contas.values()
                if x.demonstrativo == dfc
                and re.fullmatch(r"6\.03\.\d+", x.conta)
                and _ARRENDAMENTO.search(x.descricao)
                and x.valor < 0
            ),
            Decimal(0),
        ),
    )


def _despesa_financeira(linhas: Iterable[LinhaDemonstrativo]) -> Decimal | None:
    """Custo da dívida para a cobertura de juros: -(3.06.02 - ganhos/perdas que não são juros).

    Sai da 3.06.02: subconta só de câmbio ("variação cambial", sem "monetária"), e subconta
    mista câmbio+monetária quando é ganho. Fica: variação monetária pura (custo real de dívida
    em IPCA) e mista quando é perda (conservador). Petrobras 2025: 3.06.02 = -3,3 bi porque a
    mista traz +20,7 bi de ganho; sem ela, 24,1 bi. Resultado <= 0 (a 3.06.02 é ganho) fica
    assim e a cobertura vira None.
    """
    total = next((x for x in linhas if x.demonstrativo == "DRE" and x.conta == "3.06.02"), None)
    if total is None:
        return None
    fora = sum(
        (
            x.valor
            for x in linhas
            if x.demonstrativo == "DRE"
            and re.fullmatch(r"3\.06\.02\.\d+", x.conta)
            and _CAMBIAL.search(x.descricao)
            and (not _MONETARIA.search(x.descricao) or x.valor > 0)
        ),
        Decimal(0),
    )
    return -(total.valor - fora)


def _dividendos_pagos(dfc: list[LinhaDemonstrativo]) -> Decimal | None:
    # shortcut: só filhos diretos de 6.03; nenhum neto (6.03.x.y) fala de dividendos no banco
    # (dez/2026, DFP 6 anos + ITR 2 anos). Somar netos quando o filho não casar se aparecer.
    financiamento = [x for x in dfc if re.fullmatch(r"6\.03\.\d+", x.conta)]
    total = next((x.valor for x in dfc if x.conta == "6.03"), None)
    if total is None or (not financiamento and total):
        return None
    return -sum(
        (
            x.valor
            for x in financiamento
            if x.valor < 0
            and _DIVIDENDOS.search(x.descricao)
            and not _NAO_PROVENTO.search(x.descricao)
            and not (
                _SO_NAO_CONTROLADORES.search(x.descricao) and not _CONTROLADORES.search(x.descricao)
            )
        ),
        Decimal(0),
    )


def _somar(a: Decimal | None, b: Decimal) -> Decimal | None:
    return None if a is None else a + b


def _arrendamentos_fora_de_emprestimos(linhas: Iterable[LinhaDemonstrativo]) -> Decimal:
    """Passivo de arrendamento (IFRS 16) lançado em "Outras obrigações" (2.01.05 / 2.02.02).

    Convenção do projeto (decisão do usuário, 16/12/2026): arrendamento é dívida. O EBITDA pós
    IFRS 16 já não paga o aluguel; deixar o passivo fora subestima a alavancagem (varejo). Quem usa
    a conta fixa "Financiamento por Arrendamento" (2.01.04.03 / 2.02.01.03, ex.: Petrobras) já está
    dentro de 2.01.04 / 2.02.01. Aqui entram só os nós de "arrend" mais altos da árvore: pai e
    filho que casam ao mesmo tempo contariam duas vezes. DFP 2025: 261 das 662 empresas que o mapa
    aceita mudaram, nenhuma para baixo (Assaí/Sendas +10,5 bi sobre 16,3; Magazine Luiza +3,6 bi;
    WEG +0,85 bi; Petrobras igual). "Arrendamentos e concessões" (ferrovias, portos) traz junto a
    outorga a pagar, que também é dívida.
    shortcut: só 2.01.05/2.02.02; ~20 empresas lançam arrendamento em fornecedores/outras contas
    (2.02.04, 2.01.06...) onde também há provisões de arrendamento; ampliar com filtro de provisão
    se a dívida dessas empresas errar no filtro de alavancagem.
    """
    candidatas = [
        x
        for x in linhas
        if x.demonstrativo == "BPP"
        and x.conta.startswith(("2.01.05.", "2.02.02."))
        and _ARRENDAMENTO.search(x.descricao)
    ]
    codigos = {x.conta for x in candidatas}
    topo = [
        x
        for x in candidatas
        if not any(x.conta.startswith(c + ".") for c in codigos if c != x.conta)
    ]
    return sum((x.valor for x in topo), Decimal(0))


def grupo_rubrica(f: Fundamentos, setor_cvm: str | None) -> GrupoRubrica:
    """Régua da empresa: o layout manda, e o setor do cadastro da CVM corrige quem publica no
    plano geral sem ser indústria. Seguradora no plano geral (Porto: receita de seguro 32,6 bi)
    ou holding de seguros (Caixa Seguridade: receita 0, lucro por equivalência) usa a régua de
    seguradora, só com ROE: o índice combinado não sai do plano geral (sinistro misturado em
    "outras despesas"). Corretora (Wiz, Qualicorp: receita de serviços, mesmo setor) segue
    indústria: não assume risco de seguro, o mercado a avalia por margem/ROE/caixa (decisão do
    usuário, 16/12/2026).
    shortcut: holding de banco no plano geral ("Emp. Adm. Part. - Bancos") fica como indústria;
    tratar quando aparecer uma no universo filtrado."""
    if f.tipo is TipoPlano.BANCO:
        return GrupoRubrica.BANCO
    if f.tipo is TipoPlano.SEGURADORA:
        return GrupoRubrica.SEGURADORA
    if (
        setor_cvm
        and _SETOR_SEGUROS.search(setor_cvm)
        and (f.receita <= 0 or (f.receita_seguros or 0) > 0)
    ):
        return GrupoRubrica.SEGURADORA
    return GrupoRubrica.NAO_FINANCEIRA


def _modulo(v: Decimal | None) -> Decimal | None:
    return None if v is None else abs(v)


def _tipo(descricao_receita: str) -> TipoPlano:
    if "intermedia" in descricao_receita.lower():
        return TipoPlano.BANCO
    if "segurador" in descricao_receita.lower():
        return TipoPlano.SEGURADORA
    return TipoPlano.GERAL


def _nivel1(
    linhas: Iterable[LinhaDemonstrativo], demonstrativo: str, nome: str, padrao: re.Pattern[str]
) -> LinhaDemonstrativo:
    """A única conta de 1º nível (ex.: 3.11, 2.03) cuja descrição casa com `padrao`."""
    candidatas = [
        x
        for x in linhas
        if x.demonstrativo == demonstrativo
        and x.conta.count(".") == 1
        and padrao.match(x.descricao)
    ]
    if len(candidatas) != 1:
        raise ContaAusente(f"{demonstrativo}: {nome} ({len(candidatas)} contas candidatas)")
    return candidatas[0]


def _controladores(
    linhas: Iterable[LinhaDemonstrativo],
    demonstrativo: str,
    nome: str,
    total: re.Pattern[str],
    parte: re.Pattern[str],
    *,
    menos: bool,
) -> Decimal:
    """Acha a conta de 1º nível pela descrição (o código muda entre planos) e devolve a parte dos
    controladores: o filho que casa com `parte` (lucro) ou o total menos ele (PL)."""
    contas = [x for x in linhas if x.demonstrativo == demonstrativo]
    conta = _nivel1(contas, demonstrativo, nome, total)
    filhos = [
        x
        for x in contas
        if x.conta.startswith(conta.conta + ".")
        and x.conta.count(".") == 2
        and parte.search(x.descricao)
    ]
    if len(filhos) > 1:
        raise ContaAusente(f"{demonstrativo} {conta.conta}: {nome} com {len(filhos)} partes")
    if not filhos:
        if not menos and any(
            x.valor != 0
            for x in contas
            if x.conta.startswith(conta.conta + ".")
            and x.conta.count(".") == 2
            and _MINORITARIOS.search(x.descricao)
        ):
            # há parte dos não controladores mas a da controladora não foi reconhecida: o total
            # inflaria o lucro dos controladores
            raise ContaAusente(f"{demonstrativo} {conta.conta}: {nome} sem a parte da controladora")
        return conta.valor
    if menos:
        return conta.valor - filhos[0].valor
    controladora = filhos[0].valor
    minoritarios = sum(
        (
            x.valor
            for x in contas
            if x.conta.startswith(conta.conta + ".")
            and x.conta.count(".") == 2
            and _MINORITARIOS.search(x.descricao)
        ),
        Decimal(0),
    )
    # Divisão zerada (IRB 2025: total 391 mi, controladora 0, não controladores 0): usa o total.
    if controladora == 0 and minoritarios == 0:
        return conta.valor
    # Fecha com o total, aceitando o sinal dos não controladores invertido: vale a controladora.
    # Evidência de que o erro está nos não controladores, e não na controladora (73.178.600/0001-18,
    # 2024 e 2025: DRE com não controladores -272 e -389 mi, mas o PL deles é positivo e cresce de
    # 1.054,6 para 1.239,5 mi, o que só fecha com lucro positivo para eles).
    tolerancia = max(TOLERANCIA_ABSOLUTA, abs(conta.valor) * TOLERANCIA_RELATIVA)
    if any(
        abs(controladora + m - conta.valor) <= tolerancia for m in (minoritarios, -minoritarios)
    ):
        return controladora
    raise ContaAusente(
        f"{demonstrativo} {conta.conta}: controladora {controladora} + não controladores "
        f"{minoritarios} não fecha com o total {conta.valor}"
    )


def _capex(linhas: Iterable[LinhaDemonstrativo]) -> Decimal | None:
    investimento = [
        x
        for x in linhas
        if x.demonstrativo in ("DFC_MI", "DFC_MD")
        and re.fullmatch(r"6\.02\.\d+", x.conta)  # só filhos diretos: netos já estão somados
    ]
    saidas = [
        x.valor
        for x in investimento
        if x.valor < 0 and _CAPEX.search(x.descricao) and not _APLICACAO.search(x.descricao)
    ]
    return -sum(saidas, Decimal(0)) if saidas else None
