"""Mapa de contas: das linhas brutas da CVM para os fundamentos usados nos indicadores.

Entrada: as linhas de UM documento e UM período (balanço na data + DRE/DFC/DVA do período).
Contas do plano padrão da CVM (ST_CONTA_FIXA = S, conferido no DFP 2025), plano "geral":
- receita 3.01; EBIT 3.05;
- lucro: conta de 1º nível "Lucro/Prejuízo ... do Período" (3.11 no plano geral, 3.09 nos bancos
  em IFRS), a parte "Atribuído a Sócios da Empresa Controladora" quando existir;
- D&A: DVA 7.04.01 (vem negativa) -> EBITDA = EBIT + |D&A|;
- dívida bruta: empréstimos e financiamentos circulante 2.01.04 + não circulante 2.02.01;
- caixa: 1.01.01 (caixa e equivalentes) + 1.01.02 (aplicações financeiras);
- FCO: 6.01 (DFC método indireto ou direto);
- capex: soma das saídas (valor < 0) em 6.02.XX que falam de imobilizado, intangível, ativo
  contratual/da concessão (energia, saneamento), infraestrutura, propriedade para investimento
  (shoppings) ou ativo biológico (agro). Conta livre: o nome varia por empresa. Linhas líquidas
  "(aquisição) alienação" entram pelo saldo; "imobilizado e investimentos" entra inteira.
  Nenhuma conta reconhecida -> None (sem dado), nunca 0;
- PL dos controladores: conta 2.0X "Patrimônio Líquido..." menos o filho "Não Controladores".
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


@dataclass(frozen=True, slots=True)
class Fundamentos:
    """Valores em R$. Despesas vêm positivas (módulo); o resto com o sinal do demonstrativo.
    None = não se aplica ao plano ou a empresa não publicou: nunca é zero inventado."""

    tipo: TipoPlano
    receita: Decimal
    lucro: Decimal  # dos controladores
    lucro_total: Decimal  # consolidado (mesma base do FCO)
    patrimonio_liquido: Decimal  # dos controladores
    patrimonio_liquido_total: Decimal  # com não controladores (capital investido no ROIC)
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
_MONETARIA = re.compile(r"monet[áa]ri", re.IGNORECASE)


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
    base = Fundamentos(tipo, receita.valor, lucro, lucro_total, pl, pl_total)

    if tipo is TipoPlano.BANCO:
        # os códigos de 3.04.XX mudam entre os layouts de banco: só a descrição é estável
        outras = [x for x in contas.values() if re.fullmatch(r"3\.04\.\d+", x.conta)]
        adm = [abs(x.valor) for x in outras if _ADMINISTRATIVAS.search(x.descricao)]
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
            receita_servicos=sum(
                (x.valor for x in outras if _SERVICOS.search(x.descricao)), Decimal(0)
            ),
            despesas_administrativas=sum(adm, Decimal(0)) if adm else None,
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
    fco = valor("DFC_MI", "6.01")
    if fco is None:
        fco = valor("DFC_MD", "6.01")
    return replace(
        base,
        resultado_bruto=valor("DRE", "3.03"),
        ebit=ebit,
        ebitda=None if depreciacao is None else ebit + abs(depreciacao),
        despesa_financeira=_despesa_financeira(contas.values()),
        lucro_antes_ir=valor("DRE", "3.07"),
        ir=valor("DRE", "3.08"),
        divida_bruta=soma(valor("BPP", "2.01.04"), valor("BPP", "2.02.01")),
        caixa=soma(valor("BPA", "1.01.01"), valor("BPA", "1.01.02")),
        fco=fco,
        capex=_capex(contas.values()),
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
