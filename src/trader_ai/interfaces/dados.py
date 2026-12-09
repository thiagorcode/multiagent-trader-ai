"""Objetos de valor que cruzam as portas: o vocabulário comum entre núcleo e adaptadores.

São dataclasses imutáveis e sem dependência externa. Valores monetários e taxas usam
Decimal: o número guardado é exatamente o que a fonte publicou (float arredondaria).
"""

from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from enum import StrEnum


class IndicadorMacro(StrEnum):
    """Indicadores macro no vocabulário do domínio. Cada adaptador mapeia para o código da sua
    fonte (ex.: SELIC_META -> série 432 do SGS); o núcleo nunca vê esses códigos."""

    SELIC_META = "selic_meta"  # % a.a., vigente no dia
    CDI_DIARIO = "cdi_diario"  # % ao dia
    IPCA_MENSAL = "ipca_mensal"  # variação % no mês
    USD_BRL = "usd_brl"  # dólar comercial, venda, R$ por US$
    IBC_BR = "ibc_br"  # índice de atividade, dessazonalizado
    CONCESSOES_CREDITO = "concessoes_credito"  # R$ milhões no mês, total
    INADIMPLENCIA = "inadimplencia"  # % da carteira de crédito com atraso > 90 dias
    FED_FUNDS = "fed_funds"  # % a.a. (FRED)
    TREASURY_10A = "treasury_10a"  # % a.a. (FRED)


@dataclass(frozen=True, slots=True)
class PontoMacro:
    indicador: IndicadorMacro
    data: date
    valor: Decimal
    fonte: str  # ex.: "bcb_sgs:432" — rastreabilidade de onde veio o número


@dataclass(frozen=True, slots=True)
class Cotacao:
    ticker: str
    data: date
    abertura: Decimal
    maxima: Decimal
    minima: Decimal
    fechamento: Decimal
    volume_financeiro: Decimal  # R$ negociados no dia
    fonte: str


class TipoProvento(StrEnum):
    DIVIDENDO = "dividendo"
    JCP = "jcp"  # juros sobre capital próprio
    BONIFICACAO = "bonificacao"
    DESDOBRAMENTO = "desdobramento"
    GRUPAMENTO = "grupamento"


@dataclass(frozen=True, slots=True)
class Provento:
    ticker: str
    tipo: TipoProvento
    data_com: date  # último dia com direito
    data_pagamento: date | None
    valor: Decimal  # R$ por ação (dinheiro) ou fator (eventos de quantidade)
    fonte: str


@dataclass(frozen=True, slots=True)
class LinhaDemonstrativo:
    """Uma conta de um demonstrativo financeiro (formato dos dados abertos da CVM)."""

    cnpj: str
    data_referencia: date
    demonstrativo: str  # ex.: "DRE", "BPA", "BPP", "DFC"
    conta: str  # código hierárquico, ex.: "3.01"
    descricao: str
    valor: Decimal  # em R$ (já multiplicado pela escala da fonte)
    fonte: str
