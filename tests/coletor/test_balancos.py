"""Caso de uso coletar_balancos: quais anos, idempotência e falha isolada (sem internet)."""

from collections.abc import Sequence
from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy import Engine, text

from tests.banco.apoio import BancoTeste
from trader_ai.coletor.balancos import anos_a_coletar, coletar_balancos
from trader_ai.interfaces import ComposicaoCapital, FonteIndisponivel, LinhaDemonstrativo

HOJE = date(2026, 12, 15)


@pytest.mark.parametrize(
    ("hoje", "dfp", "itr"),
    [
        (date(2026, 12, 15), [2020, 2021, 2022, 2023, 2024, 2025], [2025, 2026]),
        (
            date(2027, 3, 31),
            [2020, 2021, 2022, 2023, 2024, 2025],
            [2025, 2026],
        ),  # DFP 2026 ainda não
        (date(2027, 4, 1), [2021, 2022, 2023, 2024, 2025, 2026], [2025, 2026]),
        (
            date(2027, 6, 1),
            [2021, 2022, 2023, 2024, 2025, 2026],
            [2026, 2027],
        ),  # ITR 1T27 publicado
    ],
)
def test_anos_seguem_os_prazos_da_cvm(hoje: date, dfp: list[int], itr: list[int]) -> None:
    alvos = anos_a_coletar(hoje)
    assert [a for d, a in alvos if d == "dfp"] == dfp
    assert [a for d, a in alvos if d == "itr"] == itr


class FonteFalsa:
    def __init__(self) -> None:
        self.pedidos: list[tuple[int, bool]] = []
        self.fora_do_ar: set[tuple[int, bool]] = set()
        self.acoes = 100

    def composicao_capital(self, ano: int, trimestral: bool) -> Sequence[ComposicaoCapital]:
        self.pedidos.append((ano, trimestral))
        if (ano, trimestral) in self.fora_do_ar:
            raise FonteIndisponivel("HTTP 503 (após 4 tentativas)")
        fim = date(ano, 9, 30) if trimestral else date(ano, 12, 31)
        a = self.acoes
        return [ComposicaoCapital("33.000.167/0001-01", fim, 1, a, 0, a, 1, 0, 1, "falsa")]

    def demonstrativos(self, ano: int, trimestral: bool) -> Sequence[LinhaDemonstrativo]:
        self.pedidos.append((ano, trimestral))
        if (ano, trimestral) in self.fora_do_ar:
            raise FonteIndisponivel("HTTP 503 (após 4 tentativas)")
        fim = date(ano, 9, 30) if trimestral else date(ano, 12, 31)
        return [
            LinhaDemonstrativo(
                "33.000.167/0001-01",
                "009512",
                fim,
                date(ano, 1, 1),
                "DRE",
                True,
                "3.01",
                "Receita",
                Decimal(ano),
                1,
                "falsa",
            )
        ]


def _um(engine: Engine, sql: str) -> object:
    with engine.connect() as c:
        return c.execute(text(sql)).scalar_one()


def test_anos_antigos_sao_pulados_e_recentes_recoletados(banco: BancoTeste) -> None:
    app = banco.engine("app")
    fonte = FonteFalsa()
    r = coletar_balancos(fonte, "falsa", app, HOJE)
    anos = [*(f"dfp_{a}" for a in range(2020, 2026)), "itr_2025", "itr_2026"]
    assert [(x.alvo, x.resultado.novas if x.resultado else None) for x in r] == [
        par for a in anos for par in ((a, 1), (f"capital_{a}", 1))
    ]
    fonte.pedidos.clear()
    r = coletar_balancos(fonte, "falsa", app, HOJE)
    assert fonte.pedidos == [(2025, False)] * 2 + [(2025, True)] * 2 + [(2026, True)] * 2
    assert all(x.resultado and x.resultado.novas == 0 for x in r)
    assert _um(app, "SELECT count(*) FROM demonstrativos") == 8
    assert _um(app, "SELECT count(*) FROM composicao_capital") == 8
    # revisão da fonte (ex.: recompra) vira UPDATE no mesmo documento, sem linha nova
    fonte.acoes = 90
    r = coletar_balancos(fonte, "falsa", app, HOJE)
    assert [x.resultado.alteradas for x in r if x.resultado and x.alvo.startswith("capital")] == [
        1,
        1,
        1,
    ]
    assert (
        _um(app, "SELECT sum(total - tesouraria_total) FROM composicao_capital") == 5 * 99 + 3 * 89
    )


def test_ano_que_falhou_e_refeito_e_nao_derruba_os_outros(banco: BancoTeste) -> None:
    app = banco.engine("app")
    fonte = FonteFalsa()
    fonte.fora_do_ar.add((2022, False))
    r = coletar_balancos(fonte, "falsa", app, HOJE)
    assert [x.alvo for x in r if x.erro] == ["dfp_2022", "capital_dfp_2022"] and len(r) == 16
    fonte.fora_do_ar.clear()
    fonte.pedidos.clear()
    coletar_balancos(fonte, "falsa", app, HOJE)
    assert (2022, False) in fonte.pedidos and (2021, False) not in fonte.pedidos
