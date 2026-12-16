"""Caso de uso coletar_macro contra um banco real e uma fonte falsa.

A fonte falsa satisfaz a porta FonteMacro só por ter os mesmos métodos (Protocol):
é a inversão de dependência permitindo testar a coleta sem internet.
"""

from collections.abc import Sequence
from datetime import date, timedelta
from decimal import Decimal

from sqlalchemy import Engine, text

from tests.banco.apoio import BancoTeste
from trader_ai.coletor.macro import SOBREPOSICAO, coletar_macro
from trader_ai.interfaces import FonteIndisponivel, IndicadorMacro, PontoMacro

SELIC, IPCA = IndicadorMacro.SELIC_META, IndicadorMacro.IPCA_MENSAL
HOJE = date(2026, 12, 9)


class FonteFalsa:
    def __init__(self, dados: dict[IndicadorMacro, dict[date, str]]) -> None:
        self.dados = dados
        self.fora_do_ar: set[IndicadorMacro] = set()
        self.pedidos: list[tuple[IndicadorMacro, date, date]] = []

    def suporta(self) -> frozenset[IndicadorMacro]:
        return frozenset(self.dados)

    def serie(self, indicador: IndicadorMacro, inicio: date, fim: date) -> Sequence[PontoMacro]:
        self.pedidos.append((indicador, inicio, fim))
        if indicador in self.fora_do_ar:
            raise FonteIndisponivel("HTTP 503 (após 4 tentativas)")
        return [
            PontoMacro(indicador, d, Decimal(v), "falsa")
            for d, v in sorted(self.dados[indicador].items())
            if inicio <= d <= fim
        ]


def _coletar(fonte: FonteFalsa, engine: Engine) -> dict[IndicadorMacro, tuple[int, int, int]]:
    resultados = coletar_macro(fonte, "falsa", engine, [SELIC, IPCA], date(2026, 1, 1), HOJE)
    return {
        IndicadorMacro(r.alvo): (r.resultado.recebidas, r.resultado.novas, r.resultado.alteradas)
        for r in resultados
        if r.resultado
    }


def _contar(engine: Engine, sql: str) -> int:
    with engine.connect() as c:
        return int(c.execute(text(sql)).scalar_one())


def _fonte() -> FonteFalsa:
    return FonteFalsa(
        {
            SELIC: {date(2026, 12, 8): "13.75", date(2026, 12, 9): "13.75"},
            IPCA: {date(2026, 9, 1): "0.82", date(2026, 10, 1): "0.14"},
        }
    )


def test_rodar_duas_vezes_nao_duplica(banco: BancoTeste) -> None:
    """Experimento F2.0: mesma coleta duas vezes."""
    app = banco.engine("app")
    fonte = _fonte()
    assert _coletar(fonte, app) == {SELIC: (2, 2, 0), IPCA: (2, 2, 0)}
    assert _coletar(fonte, app) == {SELIC: (2, 0, 0), IPCA: (2, 0, 0)}
    assert _contar(app, "SELECT count(*) FROM series_macro") == 4
    assert _contar(app, "SELECT count(*) FROM coletas WHERE status = 'sucesso'") == 4


def test_incremental_com_sobreposicao(banco: BancoTeste) -> None:
    app = banco.engine("app")
    fonte = _fonte()
    _coletar(fonte, app)
    fonte.pedidos.clear()
    _coletar(fonte, app)
    inicio_selic = next(ini for ind, ini, _ in fonte.pedidos if ind == SELIC)
    assert inicio_selic == date(2026, 12, 9) - SOBREPOSICAO  # não rebaixa tudo desde `desde`


def test_revisao_da_fonte_e_atualizada_e_contada(banco: BancoTeste) -> None:
    app = banco.engine("app")
    fonte = _fonte()
    _coletar(fonte, app)
    fonte.dados[IPCA][date(2026, 10, 1)] = "0.15"  # o órgão revisou o número
    assert _coletar(fonte, app)[IPCA] == (2, 0, 1)
    valor = _contar(app, "SELECT valor * 100 FROM series_macro WHERE data = '2026-10-01'")
    assert valor == 15


def test_falha_parcial_nao_derruba_os_outros(banco: BancoTeste) -> None:
    """Experimento F2.0: fonte fora do ar para um indicador."""
    app = banco.engine("app")
    fonte = _fonte()
    fonte.fora_do_ar.add(SELIC)
    resultados = coletar_macro(fonte, "falsa", app, [SELIC, IPCA], date(2026, 1, 1), HOJE)
    por_ind = {IndicadorMacro(r.alvo): r for r in resultados}
    erro_selic, resultado_ipca = por_ind[SELIC].erro, por_ind[IPCA].resultado
    assert erro_selic is not None and "503" in erro_selic
    assert resultado_ipca is not None and resultado_ipca.novas == 2
    assert _contar(app, "SELECT count(*) FROM series_macro WHERE indicador = 'selic_meta'") == 0
    assert _contar(app, "SELECT count(*) FROM coletas WHERE status = 'erro'") == 1
    assert _contar(app, "SELECT count(*) FROM coletas WHERE mensagem LIKE '%503%'") == 1


def test_registro_tem_periodo_e_duracao(banco: BancoTeste) -> None:
    app = banco.engine("app")
    _coletar(_fonte(), app)
    with app.connect() as c:
        linha = c.execute(
            text("SELECT inicio, fim, duracao_ms FROM coletas WHERE alvo = 'selic_meta'")
        ).one()
    assert linha.inicio == date(2026, 1, 1) and linha.fim == HOJE
    assert 0 <= linha.duracao_ms < timedelta(minutes=1).total_seconds() * 1000
