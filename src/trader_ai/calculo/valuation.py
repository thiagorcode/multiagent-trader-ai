"""Nota calculada do Valuation: preço justo, múltiplos e rendimento -> réguas -> nota 1-10, sem IA.

Quatro subcritérios (rubricas_agentes.yaml, `valuation`), todos calculados aqui; a IA (F4) só
ajusta premissas e nota. Situações, renormalização e alertas iguais aos do Fundamentalista
(`nota_subcriterio`, `agregar`).

1. margem_seguranca_dcf = preço justo / preço - 1 (régua `faixas_margem`).
   Taxa de desconto nominal k = (1 + juro real NTN-B + prêmio de risco) x (1 + IPCA longo) - 1:
   juro real + prêmio dá o retorno real exigido da ação; compor com o IPCA esperado o torna
   nominal, na mesma moeda dos fluxos (receita e caixa nominais). Perpetuidade g = IPCA longo
   (crescimento real zero). k <= g: sem_dado com alerta (a perpetuidade não converge).
   - Não financeiras (DCF): caixa base = média 3 anos de FCO - depreciação (EBITDA - EBIT; capex
     de manutenção ~ depreciação); se <= 0 ou sem dado, lucro médio 3 anos; se ainda <= 0,
     sem_dado. Anos 1-5 crescem pelo CAGR nominal da receita em 5 anos, limitado às premissas;
     depois, perpetuidade. Valor do acionista = valor presente - dívida bruta + caixa.
     Simplificação (especificação do usuário): desconta pelo custo do capital próprio um fluxo
     já depois dos juros (o FCO) e ainda subtrai a dívida, o que tende a subestimar o preço justo
     de empresas endividadas.
   - Bancos e seguradoras (Gordon): P/VP justo = (ROE médio 3a - g) / (k - g); preço justo =
     P/VP justo x VPA.
   Preço justo <= 0 (dívida maior que o valor da firma, ROE <= g) é sem_dado, não nota 1.
2. multiplo_vs_historico: percentil (0-100, mid-rank) do múltiplo atual entre os múltiplos de fim
   de mês dos 5 anos de `precos_mensais`.
3. multiplo_vs_pares: múltiplo / mediana dos pares - 1 (negativo = desconto).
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
    `precos_mensais`: (data, preço de fechamento do último pregão do mês), 5 anos, AJUSTADOS por
    desdobramento, grupamento e bonificação (não por dividendos): o múltiplo do mês usa as ações
    de hoje; preço bruto do COTAHIST quebra o percentil em qualquer desdobramento.
    `pares`: múltiplos atuais dos outros ativos do setor (`multiplos`), sem o próprio.
    `dividendos_pagos`: dividendos + JCP pagos no último ano fechado, em R$ (positivo)."""

    serie: Sequence[Fundamentos]
    anos: Sequence[int]
    preco: Decimal
    acoes: Decimal | None
    juro_real_ntnb: Decimal | None
    ipca_longo: Decimal | None
    precos_mensais: Sequence[tuple[date, Decimal]] = ()
    pares: Sequence[Multiplos] = ()
    dividendos_pagos: Decimal | None = None

    def __post_init__(self) -> None:
        checar_anos(self.serie, self.anos)
        if self.preco <= 0 or (self.acoes is not None and self.acoes <= 0):
            raise ValueError(f"preço {self.preco} e ações {self.acoes} precisam ser > 0")

    @property
    def valor_mercado(self) -> Decimal | None:
        return None if self.acoes is None else self.preco * self.acoes


# ------------------------------------------------------------------ múltiplos


def multiplos(preco: Decimal, acoes: Decimal, f: Fundamentos) -> Multiplos:
    """P/L, EV/EBITDA e P/VP com o preço dado e o DFP `f` (EV = valor de mercado + dívida
    líquida)."""
    vm = preco * acoes
    ev = None if f.divida_bruta is None or f.caixa is None else vm + f.divida_bruta - f.caixa
    return Multiplos(
        p_l=vm / f.lucro if f.lucro > 0 else None,
        ev_ebitda=ev / f.ebitda if ev is not None and f.ebitda and f.ebitda > 0 else None,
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
        return None, info, "sem CAGR da receita em 5 anos (faltam DFPs ou receita <= 0)"
    crescimento = min(
        max(cagr, Decimal(str(p.crescimento_minimo))), Decimal(str(p.crescimento_maximo))
    )
    info["crescimento_anos_1_5"] = crescimento
    base = media(e.serie, _caixa_manutencao, ANOS_MEDIA)
    info["fco_menos_depreciacao_3a"] = base
    if base is None or base <= 0:
        base = media(e.serie, _lucro, ANOS_MEDIA)
        info["lucro_medio_3a"] = base
    if base is None or base <= 0:
        return None, info, "caixa (FCO - depreciação) e lucro médios de 3 anos <= 0 ou sem dado"
    if ultimo.divida_bruta is None or ultimo.caixa is None:
        return None, info, "sem dívida bruta ou caixa no último DFP"
    fluxo, presente = base, Decimal(0)
    for t in range(1, ANOS_PROJECAO + 1):
        fluxo *= 1 + crescimento
        presente += fluxo / (1 + k) ** t
    terminal = fluxo * (1 + g) / (k - g) / (1 + k) ** ANOS_PROJECAO
    acionista = presente + terminal - ultimo.divida_bruta + ultimo.caixa
    info |= {"valor_firma": presente + terminal, "valor_acionista": acionista}
    if acionista <= 0:
        return None, info, "valor do acionista <= 0 (dívida líquida maior que o valor da firma)"
    return acionista / e.acoes, info, None


def _margem(e: EntradaValuation, grupo: GrupoRubrica, p: PremissasValuation) -> Resultado:
    justo, info, motivo = preco_justo(e, grupo, p)
    return (None if justo is None else justo / e.preco - 1), {"preco_justo": justo, **info}, motivo


def _multiplo_atual(e: EntradaValuation, grupo: GrupoRubrica) -> tuple[str, Decimal] | str:
    """(tipo, múltiplo atual) pelo último DFP, ou o motivo de não haver."""
    if e.acoes is None or not e.serie:
        return "sem ações em circulação ou DFP"
    atual = multiplos(e.preco, e.acoes, e.serie[-1])
    tipo = tipo_multiplo(grupo, atual)
    if tipo is None:
        return "sem P/L nem EV/EBITDA (lucro e EBITDA <= 0)"
    valor: Decimal | None = getattr(atual, tipo.value)
    return (tipo.value, valor) if valor is not None else f"sem {tipo.value} (PL <= 0)"


def _historico(e: EntradaValuation, grupo: GrupoRubrica, minimo: int) -> Resultado:
    m = _multiplo_atual(e, grupo)
    if isinstance(m, str) or e.acoes is None:
        return None, {}, str(m)
    tipo, atual = m
    acoes = e.acoes
    por_ano = dict(zip(e.anos, e.serie, strict=True))
    # shortcut: múltiplo do mês com o lucro (EBITDA, PL) do último ANO fechado, não dos 12 meses
    # móveis; trocar por LTM quando a série tiver os ITRs.
    amostra = [
        v
        for d, preco in e.precos_mensais
        if (f := por_ano.get(ano_disponivel(d))) is not None
        and (v := getattr(multiplos(preco, acoes, f), tipo)) is not None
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
    if entrada.juro_real_ntnb is not None and entrada.ipca_longo is not None:
        k = taxa_desconto(entrada.juro_real_ntnb, Decimal(str(p.premio_risco)), entrada.ipca_longo)
        if k <= entrada.ipca_longo:
            alertas.append(f"taxa de desconto {k:.2%} <= perpetuidade: preço justo sem valor")
    margem = next(
        (s.valores.get("margem_seguranca") for s in subs if s.nome == "margem_seguranca_dcf"), None
    )
    if margem is not None and margem > Decimal(str(rubrica.margem_armadilha)):
        alertas.append(
            f"margem de segurança {margem:.0%} > {rubrica.margem_armadilha:.0%}: barato demais "
            "costuma ser armadilha; explicar por que o mercado discorda"
        )
    nota, fracao, sem_nota = agregar(subs, rubrica.fracao_minima_com_dado)
    return NotaCalculada(grupo, tuple(subs), nota, fracao, tuple(alertas + sem_nota))
