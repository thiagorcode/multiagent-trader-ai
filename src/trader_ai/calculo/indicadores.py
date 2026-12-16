"""Indicadores fundamentalistas a partir dos Fundamentos (rubrica do agente Fundamentalista).

Funções puras sobre Decimal. Regra única para dado ruim: falta dado, divisor zero ou base sem
sentido (EBITDA, lucro ou capital investido <= 0) -> None. O agente recebe "sem dado", nunca um
número inventado ou um infinito. Razões em fração (0.15 = 15%).

Séries: listas de Fundamentos anuais em ordem cronológica (a mais recente por último).
"""

import statistics
from collections.abc import Sequence
from dataclasses import replace
from decimal import Decimal

from trader_ai.calculo.contas import Fundamentos, TipoPlano

ALIQUOTA_NOMINAL = Decimal("0.34")  # IR 25% + CSLL 9%: usada quando a efetiva não faz sentido


def _div(a: Decimal | None, b: Decimal | None) -> Decimal | None:
    return None if a is None or b is None or b == 0 else a / b


def _positivo(v: Decimal | None) -> Decimal | None:
    return v if v is not None and v > 0 else None


# --- um ano -----------------------------------------------------------------------------------


def margem_bruta(f: Fundamentos) -> Decimal | None:
    """Só no plano geral: em banco/seguradora "resultado bruto / receita" não é margem bruta."""
    if f.tipo is not TipoPlano.GERAL:
        return None
    return _div(f.resultado_bruto, _positivo(f.receita))


def margem_ebit(f: Fundamentos) -> Decimal | None:
    return _div(f.ebit, _positivo(f.receita))


def margem_ebitda(f: Fundamentos) -> Decimal | None:
    return _div(f.ebitda, _positivo(f.receita))


def margem_liquida(f: Fundamentos) -> Decimal | None:
    """Só no plano geral: a "receita" de banco/seguradora não é comparável."""
    if f.tipo is not TipoPlano.GERAL:
        return None
    return _div(f.lucro, _positivo(f.receita))


def aliquota_efetiva(f: Fundamentos) -> Decimal:
    """IR/CS sobre o lucro antes do IR. Fora de [0, 34%] (prejuízo, crédito fiscal, JCP grande)
    a efetiva distorce o ROIC: usa a nominal."""
    taxa = _div(-f.ir if f.ir is not None else None, _positivo(f.lucro_antes_ir))
    return taxa if taxa is not None and 0 <= taxa <= ALIQUOTA_NOMINAL else ALIQUOTA_NOMINAL


def roic(f: Fundamentos) -> Decimal | None:
    """NOPAT / capital investido; NOPAT = EBIT x (1 - alíquota); capital = PL total + dívida
    bruta - caixa, na data do balanço. shortcut: usa o capital do fim do ano, não a média
    início/fim; trocar pela média quando houver o balanço anterior à mão no chamador."""
    if f.ebit is None or f.divida_bruta is None or f.caixa is None:
        return None
    capital = _positivo(f.patrimonio_liquido_total + f.divida_bruta - f.caixa)
    return _div(f.ebit * (1 - aliquota_efetiva(f)), capital)


def divida_liquida_ebitda(f: Fundamentos) -> Decimal | None:
    """Negativo = caixa líquido. EBITDA <= 0 -> None (a razão perde o sentido)."""
    if f.divida_bruta is None or f.caixa is None:
        return None
    return _div(f.divida_bruta - f.caixa, _positivo(f.ebitda))


def cobertura_juros(f: Fundamentos) -> Decimal | None:
    """EBIT / despesa financeira. A variação cambial sai quando a empresa a publica em subconta
    (Petrobras); quando não detalha (WEG: 2,2 bi num número só), ela fica dentro e a cobertura
    sai subestimada, isto é, conservadora. Separar exige as notas explicativas.
    None também quando não há despesa (sem dívida): para o agente, "não se aplica", não risco."""
    return _div(f.ebit, _positivo(f.despesa_financeira))


def roe(f: Fundamentos) -> Decimal | None:
    """Lucro / PL, ambos dos controladores, PL do fim do ano."""
    return _div(f.lucro, _positivo(f.patrimonio_liquido))


def eficiencia_bancaria(f: Fundamentos) -> Decimal | None:
    """Despesas de pessoal e administrativas / (resultado bruto antes da PDD + serviços).
    Quanto menor, melhor. É a versão com as contas da CVM: diferente da "eficiência" dos
    releases (que tira tributos e soma outras receitas); serve para comparar bancos entre si."""
    if f.resultado_bruto is None or f.receita_servicos is None:
        return None
    return _div(f.despesas_administrativas, _positivo(f.resultado_bruto + f.receita_servicos))


def indice_combinado(f: Fundamentos) -> Decimal | None:
    """Seguradora: (despesas da atividade seguradora + administrativas) / receitas da atividade.
    Abaixo de 1 (100%) = a operação de seguros dá lucro antes do resultado financeiro."""
    if f.despesas_seguros is None or f.despesas_administrativas is None:
        return None
    return _div(f.despesas_seguros + f.despesas_administrativas, _positivo(f.receita))


# --- séries -----------------------------------------------------------------------------------


def media(valores: Sequence[Decimal | None], anos: int) -> Decimal | None:
    """Média dos `anos` mais recentes; None se faltar algum (média de 2 de 3 anos engana)."""
    ultimos = valores[-anos:]
    if len(ultimos) < anos or any(v is None for v in ultimos):
        return None
    return sum((v for v in ultimos if v is not None), Decimal(0)) / anos


def desvio_padrao(valores: Sequence[Decimal | None], anos: int) -> Decimal | None:
    """Desvio-padrão populacional dos `anos` mais recentes (estabilidade da margem)."""
    ultimos = valores[-anos:]
    if len(ultimos) < anos or any(v is None for v in ultimos):
        return None
    return statistics.pstdev(v for v in ultimos if v is not None)


def cagr_real(
    inicial: Decimal, final: Decimal, anos: int, ipca_acumulado: Decimal
) -> Decimal | None:
    """Crescimento anual composto acima da inflação. `ipca_acumulado` em fração no período
    (0.30 = 30%). Base <= 0 (prejuízo no início ou no fim) -> None: CAGR não tem sentido."""
    if inicial <= 0 or final <= 0 or anos <= 0 or ipca_acumulado <= -1:
        return None
    fator_real = final / inicial / (1 + ipca_acumulado)
    return fator_real ** (Decimal(1) / anos) - 1


def fco_sobre_lucro(serie: Sequence[Fundamentos], anos: int = 3) -> Decimal | None:
    """Qualidade do lucro: FCO somado / lucro somado nos `anos` recentes (somar suaviza o
    descasamento de capital de giro de um ano só). Lucro somado <= 0 -> None."""
    ultimos = serie[-anos:]
    if len(ultimos) < anos or any(f.fco is None for f in ultimos):
        return None
    fco = sum((f.fco for f in ultimos if f.fco is not None), Decimal(0))
    # lucro consolidado: o FCO também é consolidado (inclui a parte dos não controladores)
    return _div(fco, _positivo(sum((f.lucro_total for f in ultimos), Decimal(0))))


# --- estresse por cenário ---------------------------------------------------------------------


def estresse(
    f: Fundamentos, *, selic_atual: Decimal, selic_cenario: Decimal, variacao_ebitda: Decimal
) -> tuple[Decimal | None, Decimal | None]:
    """(dívida líquida/EBITDA, cobertura de juros) refeitos num cenário.

    - juros: a despesa de juros escala com a Selic (selic_cenario / selic_atual).
      `selic_atual` = Selic MÉDIA do ano do balanço (a despesa reflete o ano), não a de hoje.
      shortcut: supõe toda a dívida pós-fixada (CDI); dívida prefixada ou em dólar exagera o
      efeito. Melhorar quando houver o perfil da dívida (notas explicativas, fora da CVM aberta).
    - operação: EBITDA x (1 + variacao_ebitda); a depreciação fica igual, então o EBIT muda no
      mesmo valor absoluto. A variação vem de quem conhece o cenário (PIB x sensibilidade do
      setor): este módulo não inventa elasticidade.
    """
    if f.ebitda is None or f.ebit is None or selic_atual <= 0:
        return None, None
    ebitda = f.ebitda * (1 + variacao_ebitda)
    ebit = f.ebit + (ebitda - f.ebitda)
    juros = (
        None if f.despesa_financeira is None else f.despesa_financeira * selic_cenario / selic_atual
    )
    cenario = replace(f, ebit=ebit, ebitda=ebitda, despesa_financeira=juros)
    return divida_liquida_ebitda(cenario), cobertura_juros(cenario)
