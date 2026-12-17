"""Escala das ações da CVM pela quantidade teórica da B3 (dados reais de dez/2026)."""

import pytest

from trader_ai.calculo.acoes import AcoesEmCirculacao, acoes_em_circulacao
from trader_ai.config import carregar_config

ESCALA = carregar_config().universo.escala_acoes


@pytest.mark.parametrize(
    ("circulacao", "b3", "esperado"),
    [
        # PETR3 + PETR4 no IBOV: CVM em ações
        (12888732761, 2441951100 + 4410957710, AcoesEmCirculacao(12888732761, 1)),
        (4195695973, 1460506056, AcoesEmCirculacao(4195695973, 1)),  # WEGE3
        (11026524, 5337898685, AcoesEmCirculacao(11026524000, 1000)),  # ITUB4: CVM em milhares
        (4268779, 3687404862, AcoesEmCirculacao(4268779000, 1000)),  # VALE3: milhares
        # PRNR3: B3 acima da CVM (ações emitidas depois do ITR); fronteira aceita
        (57019156, 66970013, AcoesEmCirculacao(57019156, 1)),
        # KLBN11 (IBOV): unit = 1 ON + 4 PN, conta como 1 na B3 -> razão 0,129, ainda em ações
        (6241478850 - 124802017, 786869850, AcoesEmCirculacao(6116676833, 1)),
        (942744239 - 1460447, 49637028, AcoesEmCirculacao(941283792, 1)),  # TFCO4: 0,053
        (100, 5000, AcoesEmCirculacao(100000, 1000)),  # razão 50: milhares no limite (0,05)
    ],
)
def test_escala_pela_b3(circulacao: int, b3: int, esperado: AcoesEmCirculacao) -> None:
    assert acoes_em_circulacao(circulacao, b3, ESCALA) == esperado


@pytest.mark.parametrize(
    ("circulacao", "b3", "motivo"),
    [
        (100, 130, "razão B3/CVM 1.300 fora das faixas"),  # vão entre ações e milhares
        (100, 1_000, "razão B3/CVM 10.000"),  # vão, mais perto de milhares
        (100, 2, "razão B3/CVM 0.020"),  # free float de 2%: suspeito
        (100, 3000, "razão B3/CVM 30.000"),  # >= 20, mas em milhares daria free float de 3%
        (1, 5_000_000, "razão B3/CVM 5000000.000"),  # nem em milhares cabe
        (None, 10, "sem ações em circulação na CVM"),
        (10, None, "sem quantidade teórica na B3"),
    ],
)
def test_fora_das_faixas_e_sem_dado(circulacao: int | None, b3: int | None, motivo: str) -> None:
    r = acoes_em_circulacao(circulacao, b3, ESCALA)
    assert (r.acoes, r.fator) == (None, None)
    assert r.motivo is not None and r.motivo.startswith(motivo)
