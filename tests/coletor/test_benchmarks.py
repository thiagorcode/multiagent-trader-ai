"""Caso de uso coletar_benchmarks contra um banco real e fontes falsas (sem internet)."""

from collections.abc import Sequence
from datetime import date, timedelta
from decimal import Decimal

from sqlalchemy import Engine, text

from tests.banco.apoio import BancoTeste
from trader_ai.coletor.benchmarks import coletar_benchmarks, conferir_calendario
from trader_ai.coletor.macro import SOBREPOSICAO as SOBREPOSICAO_SGS
from trader_ai.interfaces import (
    FonteIndisponivel,
    IndicadorMacro,
    IndiceB3,
    PontoBenchmark,
    PontoMacro,
)

HOJE = date(2026, 12, 16)
DESDE = date(2026, 12, 1)


class FonteIndicesFalsa:
    def __init__(self) -> None:
        self.fora_do_ar: set[IndiceB3] = set()
        self.pedidos: list[tuple[IndiceB3, date, date]] = []

    def fechamentos(self, indice: IndiceB3, inicio: date, fim: date) -> Sequence[PontoBenchmark]:
        self.pedidos.append((indice, inicio, fim))
        if indice in self.fora_do_ar:
            raise FonteIndisponivel("HTTP 503 (após 4 tentativas)")
        dias = [date(2026, 12, d) for d in (11, 14, 15, 16)]  # 16 = hoje, pregão em andamento
        return [
            PontoBenchmark(indice.value, d, Decimal(100), "falsa")
            for d in dias
            if inicio <= d <= fim
        ]


class FonteMacroFalsa:
    def __init__(self) -> None:
        self.pedidos: list[tuple[date, date]] = []

    def suporta(self) -> frozenset[IndicadorMacro]:
        return frozenset({IndicadorMacro.CDI_DIARIO})

    def serie(self, indicador: IndicadorMacro, inicio: date, fim: date) -> Sequence[PontoMacro]:
        self.pedidos.append((inicio, fim))
        return [PontoMacro(indicador, date(2026, 12, 15), Decimal("0.055131"), "bcb_sgs:12")]


def _coletar(fi: FonteIndicesFalsa, engine: Engine) -> dict[str, tuple[int, int, int] | str]:
    resultados = coletar_benchmarks(
        fi, "falsa", FonteMacroFalsa(), "bcb_sgs", engine, [IndiceB3.IBOV, IndiceB3.SMLL],
        DESDE, HOJE,
    )  # fmt: skip
    return {
        r.alvo: (r.resultado.recebidas, r.resultado.novas, r.resultado.alteradas)
        if r.resultado
        else str(r.erro)
        for r in resultados
    }


def _um(engine: Engine, sql: str) -> object:
    with engine.connect() as c:
        return c.execute(text(sql)).scalar_one()


def test_idempotente_incremental_e_sem_o_dia_de_hoje(banco: BancoTeste) -> None:
    app = banco.engine("app")
    fi = FonteIndicesFalsa()
    esperado_1 = {
        "benchmark_ibov": (3, 3, 0),
        "benchmark_smll": (3, 3, 0),
        "benchmark_cdi": (1, 1, 0),
    }
    assert _coletar(fi, app) == esperado_1
    assert fi.pedidos[0] == (IndiceB3.IBOV, DESDE, HOJE - timedelta(days=1))
    esperado_2 = {
        "benchmark_ibov": (3, 0, 0),
        "benchmark_smll": (3, 0, 0),
        "benchmark_cdi": (1, 0, 0),
    }
    assert _coletar(fi, app) == esperado_2
    # 2ª rodada: a partir do último gravado (15/12) menos 7 dias
    assert fi.pedidos[-1] == (IndiceB3.SMLL, date(2026, 12, 8), HOJE - timedelta(days=1))
    assert _um(app, "SELECT count(*) FROM benchmarks_diarios") == 7
    assert _um(app, "SELECT count(*) FROM benchmarks_diarios WHERE data = '2026-12-16'") == 0
    assert _um(app, "SELECT valor FROM benchmarks_diarios WHERE indice = 'CDI'") == Decimal(
        "0.055131"
    )


def test_indice_fora_do_ar_nao_derruba_os_outros(banco: BancoTeste) -> None:
    app = banco.engine("app")
    fi = FonteIndicesFalsa()
    fi.fora_do_ar.add(IndiceB3.IBOV)
    r = _coletar(fi, app)
    assert "503" in str(r["benchmark_ibov"]) and r["benchmark_smll"] == (3, 3, 0)
    assert r["benchmark_cdi"] == (1, 1, 0)


def test_cdi_usa_a_sobreposicao_do_sgs(banco: BancoTeste) -> None:
    """Revisão do SGS dentro de 90 dias chega a benchmarks_diarios como chega a series_macro."""
    app = banco.engine("app")
    macro = FonteMacroFalsa()
    for _ in range(2):
        coletar_benchmarks(
            FonteIndicesFalsa(), "falsa", macro, "bcb_sgs", app, [], date(2026, 1, 1), HOJE
        )
    assert macro.pedidos[-1] == (date(2026, 12, 15) - SOBREPOSICAO_SGS, HOJE)


def test_conferencia_de_calendario_acusa_pregao_sem_preco(banco: BancoTeste) -> None:
    app = banco.engine("app")
    _coletar(FonteIndicesFalsa(), app)  # IBOV em 11, 14 e 15/12; CDI em 15/12 não conta
    with app.begin() as c:
        c.execute(
            text(
                "INSERT INTO precos_diarios (ticker, data, fechamento, volume_financeiro, fonte) "
                "VALUES ('PETR4', '2026-12-11', 1, 1, 't'), ('VALE3', '2026-12-15', 1, 1, 't')"
            )
        )
    r = conferir_calendario(app, DESDE, HOJE - timedelta(days=1))
    assert r.erro == "1 pregões do IBOV sem preço: 14/12/2026"
    with app.connect() as c:
        status = c.execute(
            text("SELECT status, mensagem FROM coletas WHERE alvo = 'conferencia_calendario'")
        ).one()
    assert status == ("erro", r.erro)
    # fora da janela o buraco não é olhado
    assert conferir_calendario(app, date(2026, 12, 15), date(2026, 12, 15)).erro is None
