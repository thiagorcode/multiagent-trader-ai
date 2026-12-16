"""Caso de uso coletar_focus contra um banco real e uma fonte falsa (sem internet)."""

from collections.abc import Sequence
from datetime import date
from decimal import Decimal

from sqlalchemy import Engine, text

from tests.banco.apoio import BancoTeste
from trader_ai.coletor.focus import SOBREPOSICAO, coletar_focus
from trader_ai.interfaces import ExpectativaAnual, FonteIndisponivel, IndicadorFocus

IPCA, SELIC = IndicadorFocus.IPCA, IndicadorFocus.SELIC
HOJE = date(2026, 12, 11)

# indicador -> (data da pesquisa, ano de referência) -> mediana
Dados = dict[IndicadorFocus, dict[tuple[date, int], str]]


class FonteFalsa:
    def __init__(self, dados: Dados) -> None:
        self.dados = dados
        self.fora_do_ar: set[IndicadorFocus] = set()
        self.pedidos: list[tuple[IndicadorFocus, date, date]] = []

    def expectativas_anuais(
        self, indicador: IndicadorFocus, inicio: date, fim: date
    ) -> Sequence[ExpectativaAnual]:
        self.pedidos.append((indicador, inicio, fim))
        if indicador in self.fora_do_ar:
            raise FonteIndisponivel("HTTP 503 (após 4 tentativas)")
        return [
            ExpectativaAnual(indicador, d, ano, Decimal(v), 40, "falsa")
            for (d, ano), v in sorted(self.dados[indicador].items())
            if inicio <= d <= fim
        ]


def _fonte() -> FonteFalsa:
    return FonteFalsa(
        {
            IPCA: {(HOJE, 2026): "5.2", (HOJE, 2027): "5.3188"},
            SELIC: {(HOJE, 2027): "13"},
        }
    )


def _coletar(fonte: FonteFalsa, engine: Engine) -> dict[str, tuple[int, int, int]]:
    resultados = coletar_focus(fonte, "falsa", engine, [IPCA, SELIC], date(2026, 1, 1), HOJE)
    return {
        r.alvo: (r.resultado.recebidas, r.resultado.novas, r.resultado.alteradas)
        for r in resultados
        if r.resultado
    }


def _um(engine: Engine, sql: str) -> object:
    with engine.connect() as c:
        return c.execute(text(sql)).scalar_one()


def test_rodar_duas_vezes_nao_duplica(banco: BancoTeste) -> None:
    app = banco.engine("app")
    fonte = _fonte()
    assert _coletar(fonte, app) == {"ipca": (2, 2, 0), "selic": (1, 1, 0)}
    assert _coletar(fonte, app) == {"ipca": (2, 0, 0), "selic": (1, 0, 0)}
    assert _um(app, "SELECT count(*) FROM expectativas_focus") == 3
    assert _um(
        app,
        "SELECT mediana FROM expectativas_focus WHERE ano_referencia = 2027 AND indicador = 'ipca'",
    ) == Decimal("5.3188")


def test_incremental_com_sobreposicao(banco: BancoTeste) -> None:
    app = banco.engine("app")
    fonte = _fonte()
    _coletar(fonte, app)
    fonte.pedidos.clear()
    _coletar(fonte, app)
    assert fonte.pedidos[0] == (IPCA, HOJE - SOBREPOSICAO, HOJE)


def test_revisao_da_fonte_e_atualizada_e_contada(banco: BancoTeste) -> None:
    app = banco.engine("app")
    fonte = _fonte()
    _coletar(fonte, app)
    fonte.dados[IPCA][(HOJE, 2027)] = "5.4"
    assert _coletar(fonte, app)["ipca"] == (2, 0, 1)
    assert _um(
        app,
        "SELECT mediana FROM expectativas_focus WHERE ano_referencia = 2027 AND indicador = 'ipca'",
    ) == Decimal("5.4")


def test_falha_parcial_nao_derruba_os_outros(banco: BancoTeste) -> None:
    app = banco.engine("app")
    fonte = _fonte()
    fonte.fora_do_ar.add(IPCA)
    resultados = coletar_focus(fonte, "falsa", app, [IPCA, SELIC], date(2026, 1, 1), HOJE)
    por_alvo = {r.alvo: r for r in resultados}
    assert por_alvo["ipca"].erro is not None and "503" in por_alvo["ipca"].erro
    assert por_alvo["selic"].resultado is not None
    assert _um(app, "SELECT count(*) FROM expectativas_focus WHERE indicador = 'ipca'") == 0
    assert _um(app, "SELECT count(*) FROM coletas WHERE status = 'erro' AND alvo = 'ipca'") == 1
