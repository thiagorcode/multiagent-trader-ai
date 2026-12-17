"""Número de ações em unidade a partir da composição do capital da CVM, que vem sem unidade.

A CVM publica a composição do capital como cada empresa preencheu: em ações (Petrobras, WEG) ou
em milhares de ações (Itaú, Vale), sem coluna de escala. A quantidade teórica da B3 (free float
da carteira do índice) está sempre em ações e fica entre ~5% e 100% das ações em circulação.
Então a razão B3/CVM revela a escala: perto de 0,05-1 -> em ações; centenas -> em milhares.
Fora das faixas (vão entre elas, ou sem um dos dados) -> None com o motivo: nunca chuta.

Como chamar (F3.2d):
- `quantidade_b3` = soma das quantidades teóricas da empresa em UM índice de free float (IBOV ou
  SMLL, a maior), ligada por `ativos.cnpj` (tem as correções de cadastro_ativos.yaml). Nunca IDIV
  (a quantidade não é o free float) e nunca somar entre índices (contaria duas vezes);
- o fator vem da carteira atual contra o documento mais recente. Em documento antigo, só aplicar
  se o fator recalculado for o mesmo (a empresa pode ter mudado a unidade entre documentos);
- units contam como uma ação na soma e abaixam a razão (KLBN11 = 1 ON + 4 PN: 0,129 em vez de
  ~0,6). shortcut: cabe na faixa hoje; se uma unit cair abaixo do mínimo, contar ações por unit.
O valor de mercado por espécie fica na F3.2d.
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
    if (
        razao >= escala.razao_milhares_min
        and escala.razao_em_acoes_min <= razao / 1000 <= escala.razao_em_acoes_max
    ):
        return AcoesEmCirculacao(circulacao_cvm * 1000, 1000)
    return AcoesEmCirculacao(None, None, f"razão B3/CVM {razao:.3f} fora das faixas")
