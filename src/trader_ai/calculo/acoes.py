"""Número de ações em unidade a partir da composição do capital da CVM, que vem sem unidade.

A CVM publica a composição do capital como cada empresa preencheu: em ações (Petrobras, WEG) ou
em milhares de ações (Itaú, Vale), sem coluna de escala. A quantidade teórica da B3 (free float
da carteira do índice) está sempre em ações e fica entre ~5% e 100% das ações em circulação.
Então a razão B3/CVM revela a escala: perto de 0,05-1 -> em ações; centenas -> em milhares.
Fora das faixas (vão entre elas, ou sem um dos dados) -> None com o motivo: nunca chuta.

A soma da B3 é por empresa (todas as espécies e units no índice). shortcut: units contam como
uma ação na soma (SANB11 = 2 ações), o que só abaixa a razão e não confunde as faixas; o valor
de mercado por espécie fica na F3.2d.
"""

from dataclasses import dataclass
from decimal import Decimal

from trader_ai.config.carteira import EscalaAcoes


@dataclass(frozen=True, slots=True)
class AcoesEmCirculacao:
    acoes: int | None  # em ações; None = escala indefinida (ver motivo)
    fator: int | None  # 1 = CVM em ações, 1000 = CVM em milhares
    motivo: str | None = None


def acoes_em_circulacao(
    circulacao_cvm: int | None, quantidade_b3: int | None, escala: EscalaAcoes
) -> AcoesEmCirculacao:
    if not circulacao_cvm or circulacao_cvm <= 0:
        return AcoesEmCirculacao(None, None, "sem ações em circulação na CVM")
    if not quantidade_b3 or quantidade_b3 <= 0:
        return AcoesEmCirculacao(None, None, "sem quantidade teórica na B3")
    razao = Decimal(quantidade_b3) / circulacao_cvm
    if escala.razao_em_acoes_min <= razao <= escala.razao_em_acoes_max:
        return AcoesEmCirculacao(circulacao_cvm, 1)
    # em milhares, a razão corrigida também precisa caber na faixa de ações
    if razao >= escala.razao_milhares_min and razao / 1000 <= escala.razao_em_acoes_max:
        return AcoesEmCirculacao(circulacao_cvm * 1000, 1000)
    return AcoesEmCirculacao(None, None, f"razão B3/CVM {razao:.3f} fora das faixas")
