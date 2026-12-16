"""Caso de uso coletar_balancos: quais anos, idempotência e falha isolada (sem internet)."""

from collections.abc import Sequence
from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy import Engine, text

from tests.banco.apoio import BancoTeste
from trader_ai.coletor.balancos import anos_a_coletar, coletar_balancos
from trader_ai.interfaces import FonteIndisponivel, LinhaDemonstrativo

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
    assert [(x.alvo, x.resultado.novas if x.resultado else None) for x in r] == [
        ("dfp_2020", 1),
        ("dfp_2021", 1),
        ("dfp_2022", 1),
        ("dfp_2023", 1),
        ("dfp_2024", 1),
        ("dfp_2025", 1),
        ("itr_2025", 1),
        ("itr_2026", 1),
    ]
    fonte.pedidos.clear()
    r = coletar_balancos(fonte, "falsa", app, HOJE)
    assert fonte.pedidos == [(2025, False), (2025, True), (2026, True)]
    assert all(x.resultado and x.resultado.novas == 0 for x in r)
    assert _um(app, "SELECT count(*) FROM demonstrativos") == 8


def test_ano_que_falhou_e_refeito_e_nao_derruba_os_outros(banco: BancoTeste) -> None:
    app = banco.engine("app")
    fonte = FonteFalsa()
    fonte.fora_do_ar.add((2022, False))
    r = coletar_balancos(fonte, "falsa", app, HOJE)
    assert [x.alvo for x in r if x.erro] == ["dfp_2022"] and len(r) == 8
    fonte.fora_do_ar.clear()
    fonte.pedidos.clear()
    coletar_balancos(fonte, "falsa", app, HOJE)
    assert (2022, False) in fonte.pedidos and (2021, False) not in fonte.pedidos
