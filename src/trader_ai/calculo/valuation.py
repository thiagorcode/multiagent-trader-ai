"""Nota calculada do Valuation: preço justo, múltiplos e rendimento -> réguas -> nota 1-10, sem IA.

Quatro subcritérios (rubricas_agentes.yaml, `valuation`), todos calculados aqui; a IA (F4) só
ajusta premissas e nota. Situações, renormalização e alertas iguais aos do Fundamentalista
(`nota_subcriterio`, `agregar`).

1. margem_seguranca_dcf = preço justo / preço - 1 (régua `faixas_margem`).
   Taxa de desconto nominal k = (1 + juro real NTN-B + prêmio de risco) x (1 + IPCA longo) - 1:
   juro real + prêmio dá o retorno real exigido da ação; compor com o IPCA esperado o torna
   nominal, na mesma moeda dos fluxos (receita e caixa nominais). Perpetuidade g = IPCA longo
   (crescimento real zero). k <= g: sem_dado com o motivo (a perpetuidade não converge).
   - Não financeiras (DCF ao acionista): caixa base = média 3 anos de FCO - depreciação total
     (EBITDA - EBIT; capex de manutenção ~ depreciação). Com IFRS 16 o aluguel sai do FCO (vai
     para o financiamento), mas a depreciação do direito de uso entra na depreciação total e faz
     o papel do aluguel: subtrair também o arrendamento pago contaria o aluguel duas vezes.
     O FCO é consolidado: o caixa base é multiplicado pela fração dos controladores (média 3a de
     lucro / lucro total, só nos anos com lucro total > 0; nenhum ano válido -> sem_dado).
     Caixa base <= 0 ou sem dado -> lucro médio 3 anos (já dos controladores); se ainda <= 0,
     sem_dado. Anos 1-5 crescem pelo CAGR nominal da receita em 5 anos, limitado às premissas;
     sem CAGR (< 6 DFPs ou receita <= 0), o piso (`crescimento_minimo`) com alerta
     "crescimento_sem_historico"; depois, perpetuidade.
     shortcut: crescer até 15% a.a. com caixa de manutenção supõe que não há investimento de
     expansão nem capital de giro; a IA ajusta isso por cenário na F4. FCO e lucro já
     vêm depois dos juros (fluxo ao acionista), descontados pelo custo do capital próprio k:
     preço justo = valor presente / ações, sem subtrair dívida nem somar caixa.
     shortcut: empresa que classifica juros pagos no financiamento (opção do CPC 03) tem o caixa
     base superestimado; descontar os juros pagos quando a DFC os trouxer separados.
   - Bancos e seguradoras (Gordon): P/VP justo = (ROE médio 3a - g) / (k - g); preço justo =
     P/VP justo x VPA.
   Gordon com ROE <= g (preço justo <= 0) é sem_dado, não nota 1.
2. multiplo_vs_historico: percentil (0-100, mid-rank) do múltiplo atual entre os múltiplos de fim
   de mês dos 5 anos de `valor_mercado_mensal`.
3. multiplo_vs_pares: múltiplo / mediana dos pares - 1 (negativo = desconto). O "ajustado pela
   nota fundamentalista" da rubrica não é calculado aqui: fica para a IA na F4 (ajuste ±2).
4. rendimento_vs_renda_fixa: earnings yield (lucro / valor de mercado) - juro real da NTN-B. O
   dividend yield vai em `valores`, sem entrar na nota.

Múltiplo: bancos e seguradoras P/VP; demais P/L, ou EV/EBITDA se o P/L do último DFP não existir
(lucro <= 0). O mesmo tipo vale para o histórico e para os pares (comparáveis entre si); pontos e
pares sem esse múltiplo (base <= 0) ficam fora da amostra.
"""

import statistics
from collections.abc import Callable, Sequence
from dataclasses import dataclass, replace
from datetime import date
from decimal import Decimal
from enum import StrEnum

from trader_ai.calculo.contas import Fundamentos, GrupoRubrica
from trader_ai.calculo.fundamentalista import (
    NotaCalculada,
    NotaSubcriterio,
    agregar,
    checar_anos,
    nota_subcriterio,
)
from trader_ai.calculo.indicadores import cagr_real, media, roe
from trader_ai.config.rubricas import PremissasValuation, RubricaValuation

ANOS_PROJECAO = 5  # "DCF simplificado (5 anos + perpetuidade)"
ANOS_CRESCIMENTO = 5  # CAGR da receita em 5 anos (6 DFPs)
ANOS_MEDIA = 3  # caixa base, lucro e ROE médios de 3 anos
LIMITE_TAXA = Decimal("0.5")  # juro/IPCA em fração; 7.22 (%, como no banco) é erro de unidade
MES_DFP_DISPONIVEL = 4  # prazo da CVM para o DFP: 31/mar; a partir de abril o do ano anterior vale


class TipoMultiplo(StrEnum):
    P_L = "p_l"
    EV_EBITDA = "ev_ebitda"
    P_VP = "p_vp"


@dataclass(frozen=True, slots=True)
class Multiplos:
    """Múltiplos de um ativo num preço. None = sem dado ou base <= 0 (múltiplo sem sentido)."""

    p_l: Decimal | None = None
    ev_ebitda: Decimal | None = None
    p_vp: Decimal | None = None


@dataclass(frozen=True, slots=True)
class EntradaValuation:
    """Números prontos para o valuation de UM ticker (montados pela F3.2d).

    `serie`/`anos`: DFPs anuais em ordem, anos consecutivos (como no Fundamentalista).
    `preco`: preço atual do ticker; `acoes`: ações em circulação da empresa (todas as classes).
    shortcut: valor de mercado = ações totais x preço do ticker, mesmo com ON e PN de preços
    diferentes; usar o preço de cada classe quando a F3.2d tiver os dois.
    `juro_real_ntnb` e `ipca_longo`: frações ao ano (0.07 = 7%).
    `valor_mercado_mensal`: (data, preço do último pregão do mês x ações em circulação vigentes
    naquela data), 5 anos. Preço e ações andam juntos, então desdobramento e grupamento não
    quebram o múltiplo com o preço bruto do COTAHIST.
    shortcut: no mês de um desdobramento, as ações só mudam no próximo ITR/DFP, e o valor de
    mercado fica defasado até lá; usar as ações da B3 (data do evento) quando houver a fonte.
    `pares`: múltiplos atuais dos outros ativos do setor (`multiplos`), sem o próprio.
    `dividendos_pagos`: dividendos + JCP pagos no último ano fechado, em R$ (positivo)."""

    serie: Sequence[Fundamentos]
    anos: Sequence[int]
    preco: Decimal
    acoes: Decimal | None
    juro_real_ntnb: Decimal | None
    ipca_longo: Decimal | None
    valor_mercado_mensal: Sequence[tuple[date, Decimal]] = ()
    pares: Sequence[Multiplos] = ()
    dividendos_pagos: Decimal | None = None

    def __post_init__(self) -> None:
        checar_anos(self.serie, self.anos)
        if self.preco <= 0 or (self.acoes is not None and self.acoes <= 0):
            raise ValueError(f"preço {self.preco} e ações {self.acoes} precisam ser > 0")
        for nome, taxa in (
            ("juro_real_ntnb", self.juro_real_ntnb),
            ("ipca_longo", self.ipca_longo),
        ):
            if taxa is not None and not -LIMITE_TAXA < taxa < LIMITE_TAXA:
                raise ValueError(f"{nome} {taxa} fora de (-0.5; 0.5): passe fração, não % (7.22)")

    @property
    def valor_mercado(self) -> Decimal | None:
        return None if self.acoes is None else self.preco * self.acoes


# ------------------------------------------------------------------ múltiplos


def multiplos(vm: Decimal, f: Fundamentos) -> Multiplos:
    """P/L, EV/EBITDA e P/VP com o valor de mercado `vm` e o DFP `f`. EV = vm + dívida líquida +
    PL dos não controladores: o EBITDA é consolidado, então o EV também precisa ser."""
    minoritarios = f.patrimonio_liquido_total - f.patrimonio_liquido
    ev = (
        None
        if f.divida_bruta is None or f.caixa is None
        else vm + f.divida_bruta - f.caixa + minoritarios
    )
    return Multiplos(
        p_l=vm / f.lucro if f.lucro > 0 else None,
        # EV <= 0 (caixa maior que valor de mercado + dívida): múltiplo sem sentido
        ev_ebitda=ev / f.ebitda if ev and ev > 0 and f.ebitda and f.ebitda > 0 else None,
        p_vp=vm / f.patrimonio_liquido if f.patrimonio_liquido > 0 else None,
    )


def tipo_multiplo(grupo: GrupoRubrica, atual: Multiplos) -> TipoMultiplo | None:
    if grupo is not GrupoRubrica.NAO_FINANCEIRA:
        return TipoMultiplo.P_VP
    if atual.p_l is not None:
        return TipoMultiplo.P_L
    return TipoMultiplo.EV_EBITDA if atual.ev_ebitda is not None else None


def ano_disponivel(d: date) -> int:
    """Ano do último DFP que já tinha de estar publicado na data `d` (prazo da CVM: março)."""
    return d.year - 1 if d.month >= MES_DFP_DISPONIVEL else d.year - 2


def percentil(atual: Decimal, amostra: Sequence[Decimal]) -> Decimal:
    """Percentil mid-rank (0-100): % da amostra abaixo do atual + metade dos iguais."""
    menores = sum(1 for v in amostra if v < atual)
    iguais = sum(1 for v in amostra if v == atual)
    return Decimal(100) * (menores + Decimal(iguais) / 2) / len(amostra)


# ------------------------------------------------------------------ subcritérios

# (valor que vai para a régua, informações extras para auditoria, motivo se sem valor)
Resultado = tuple[Decimal | None, dict[str, Decimal | None], str | None]


def taxa_desconto(juro_real: Decimal, premio: Decimal, ipca: Decimal) -> Decimal:
    return (1 + juro_real + premio) * (1 + ipca) - 1


def _caixa_manutencao(f: Fundamentos) -> Decimal | None:
    if f.fco is None or f.ebitda is None or f.ebit is None:
        return None
    return f.fco - (f.ebitda - f.ebit)


def _lucro(f: Fundamentos) -> Decimal:
    return f.lucro


def _fracoes_brutas(serie: Sequence[Fundamentos]) -> list[Decimal]:
    return [f.lucro / f.lucro_total for f in serie[-ANOS_MEDIA:] if f.lucro_total > 0]


def fracao_controladores(serie: Sequence[Fundamentos]) -> Decimal | None:
    """Média de lucro / lucro total nos últimos 3 anos com lucro total > 0 (None se nenhum),
    cada ano limitado a [0, 1] (fora disso o dado é estranho: alerta em `nota_valuation`)."""
    fracoes = [min(max(v, Decimal(0)), Decimal(1)) for v in _fracoes_brutas(serie)]
    return sum(fracoes, Decimal(0)) / len(fracoes) if fracoes else None


def preco_justo(e: EntradaValuation, grupo: GrupoRubrica, p: PremissasValuation) -> Resultado:
    """Preço justo por ação (DCF ou Gordon) e as premissas usadas."""
    if e.juro_real_ntnb is None or e.ipca_longo is None or e.acoes is None or not e.serie:
        return None, {}, "sem juro real da NTN-B, IPCA longo, ações ou DFP"
    k = taxa_desconto(e.juro_real_ntnb, Decimal(str(p.premio_risco)), e.ipca_longo)
    g = e.ipca_longo
    info: dict[str, Decimal | None] = {"taxa_desconto": k, "crescimento_perpetuidade": g}
    if k <= g:
        return None, info, f"taxa de desconto {k:.2%} <= crescimento na perpetuidade {g:.2%}"
    ultimo = e.serie[-1]

    if grupo is not GrupoRubrica.NAO_FINANCEIRA:  # Gordon
        roe_medio = media(e.serie, roe, ANOS_MEDIA)
        info["roe_medio_3a"] = roe_medio
        if roe_medio is None or roe_medio <= g or ultimo.patrimonio_liquido <= 0:
            return None, info, "Gordon sem sentido: ROE médio sem dado ou <= g, ou PL <= 0"
        p_vp_justo = (roe_medio - g) / (k - g)
        info["p_vp_justo"] = p_vp_justo
        return p_vp_justo * ultimo.patrimonio_liquido / e.acoes, info, None

    cagr = cagr_real(e.serie, lambda f: f.receita, ANOS_CRESCIMENTO, Decimal(0))  # IPCA 0: nominal
    info["cagr_receita_5a"] = cagr
    if cagr is None:
        info["crescimento_sem_historico"] = Decimal(1)
    piso = Decimal(str(p.crescimento_minimo))
    crescimento = min(max(piso if cagr is None else cagr, piso), Decimal(str(p.crescimento_maximo)))
    info["crescimento_anos_1_5"] = crescimento
    base = media(e.serie, _caixa_manutencao, ANOS_MEDIA)
    info["caixa_base_consolidado_3a"] = base
    if base is not None and base > 0:
        fracao = fracao_controladores(e.serie)
        info["fracao_controladores"] = fracao
        if fracao is None:
            return None, info, "sem fração dos controladores (lucro total <= 0 nos 3 anos)"
        base *= fracao
        info["caixa_base_3a"] = base
    if base is None or base <= 0:
        base = media(e.serie, _lucro, ANOS_MEDIA)
        info["lucro_medio_3a"] = base
    if base is None or base <= 0:
        return None, info, "caixa base e lucro médios de 3 anos <= 0 ou sem dado"
    fluxo, presente = base, Decimal(0)
    for t in range(1, ANOS_PROJECAO + 1):
        fluxo *= 1 + crescimento
        presente += fluxo / (1 + k) ** t
    terminal = fluxo * (1 + g) / (k - g) / (1 + k) ** ANOS_PROJECAO
    info["valor_acionista"] = presente + terminal
    return (presente + terminal) / e.acoes, info, None


def _margem(e: EntradaValuation, grupo: GrupoRubrica, p: PremissasValuation) -> Resultado:
    justo, info, motivo = preco_justo(e, grupo, p)
    return (None if justo is None else justo / e.preco - 1), {"preco_justo": justo, **info}, motivo


def _multiplo_atual(e: EntradaValuation, grupo: GrupoRubrica) -> tuple[str, Decimal] | str:
    """(tipo, múltiplo atual) pelo último DFP, ou o motivo de não haver."""
    if e.valor_mercado is None or not e.serie:
        return "sem ações em circulação ou DFP"
    atual = multiplos(e.valor_mercado, e.serie[-1])
    tipo = tipo_multiplo(grupo, atual)
    if tipo is None:
        return "sem P/L nem EV/EBITDA (lucro e EBITDA <= 0)"
    valor: Decimal | None = getattr(atual, tipo.value)
    return (tipo.value, valor) if valor is not None else f"sem {tipo.value} (PL <= 0)"


def _historico(e: EntradaValuation, grupo: GrupoRubrica, minimo: int) -> Resultado:
    m = _multiplo_atual(e, grupo)
    if isinstance(m, str):
        return None, {}, m
    tipo, atual = m
    por_ano = dict(zip(e.anos, e.serie, strict=True))
    # shortcut: múltiplo do mês com o lucro (EBITDA, PL) do último ANO fechado, não dos 12 meses
    # móveis; trocar por LTM quando a série tiver os ITRs.
    amostra = [
        v
        for d, vm in e.valor_mercado_mensal
        if (f := por_ano.get(ano_disponivel(d))) is not None
        and (v := getattr(multiplos(vm, f), tipo)) is not None
    ]
    info: dict[str, Decimal | None] = {tipo: atual, "meses_validos": Decimal(len(amostra))}
    if len(amostra) < minimo:
        return None, info, f"só {len(amostra)} meses com {tipo} válido (mínimo {minimo})"
    return percentil(atual, amostra), info, None


def _pares(e: EntradaValuation, grupo: GrupoRubrica, minimo: int) -> Resultado:
    m = _multiplo_atual(e, grupo)
    if isinstance(m, str):
        return None, {}, m
    tipo, atual = m
    valores = [v for par in e.pares if (v := getattr(par, tipo)) is not None]
    info: dict[str, Decimal | None] = {tipo: atual, "pares_validos": Decimal(len(valores))}
    if len(valores) < minimo:
        return None, info, f"só {len(valores)} pares com {tipo} válido (mínimo {minimo})"
    mediana = statistics.median(valores)
    if mediana <= 0:  # só com EV/EBITDA; P/L e P/VP de pares já são > 0
        return None, info, f"mediana dos pares {mediana} <= 0"
    info["mediana_pares"] = mediana
    return atual / mediana - 1, info, None


def _rendimento(e: EntradaValuation) -> Resultado:
    vm = e.valor_mercado
    if vm is None or e.juro_real_ntnb is None or not e.serie:
        return None, {}, "sem ações em circulação, juro real da NTN-B ou DFP"
    ey = e.serie[-1].lucro / vm
    dy = None if e.dividendos_pagos is None else e.dividendos_pagos / vm
    info = {"earnings_yield": ey, "dividend_yield": dy, "juro_real_ntnb": e.juro_real_ntnb}
    return ey - e.juro_real_ntnb, info, None


# ------------------------------------------------------------------ nota


def nota_valuation(
    rubrica: RubricaValuation,
    grupo: GrupoRubrica,
    entrada: EntradaValuation,
    premissas: PremissasValuation | None = None,
) -> NotaCalculada:
    """Nota do Valuation. `premissas` padrão: as da rubrica (a F4 passa as de cada cenário)."""
    p = rubrica.premissas if premissas is None else premissas
    calculos: dict[str, tuple[str, Callable[[], Resultado]]] = {
        "margem_seguranca_dcf": ("margem_seguranca", lambda: _margem(entrada, grupo, p)),
        "multiplo_vs_historico": (
            "percentil_5a",
            lambda: _historico(entrada, grupo, rubrica.minimo_meses_historico),
        ),
        "multiplo_vs_pares": (
            "premio_vs_mediana",
            lambda: _pares(entrada, grupo, rubrica.minimo_pares),
        ),
        "rendimento_vs_renda_fixa": (
            "earnings_yield_menos_ntnb",
            lambda: _rendimento(entrada),
        ),
    }
    subs: list[NotaSubcriterio] = []
    alertas: list[str] = []
    for nome, sub in rubrica.subcriterios.items():
        if nome not in calculos:
            raise ValueError(f"subcritério valuation.{nome} da rubrica sem cálculo no código")
        chave, calcular = calculos[nome]
        valor, info, motivo = calcular()
        faixas = sub.faixas_margem if nome == "margem_seguranca_dcf" else None
        s = nota_subcriterio(nome, sub, {chave: valor}, faixas)
        subs.append(replace(s, valores={**s.valores, **info}, motivo=motivo or s.motivo))
    dcf = next((s.valores for s in subs if s.nome == "margem_seguranca_dcf"), {})
    if "crescimento_sem_historico" in dcf:
        alertas.append(
            "crescimento_sem_historico: sem CAGR da receita em 5 anos (< 6 DFPs ou receita <= 0); "
            f"DCF com o piso de {p.crescimento_minimo:.0%} nos anos 1-5"
        )
    if "fracao_controladores" in dcf:
        alertas += [
            f"lucro dos controladores / lucro total = {v:.2f} fora de [0, 1] (limitado): "
            "conferir o DFP"
            for v in _fracoes_brutas(entrada.serie)
            if not 0 <= v <= 1
        ]
    margem = dcf.get("margem_seguranca")
    if margem is not None and margem > Decimal(str(rubrica.margem_armadilha)):
        alertas.append(
            f"margem de segurança {margem:.0%} > {rubrica.margem_armadilha:.0%}: barato demais "
            "costuma ser armadilha; explicar por que o mercado discorda"
        )
    nota, fracao, sem_nota = agregar(subs, rubrica.fracao_minima_com_dado)
    return NotaCalculada(grupo, tuple(subs), nota, fracao, tuple(alertas + sem_nota))
