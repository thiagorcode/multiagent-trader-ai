"""Caso de uso coletar_precos contra um banco real e uma fonte falsa (sem internet)."""

from collections.abc import Sequence
from datetime import date
from decimal import Decimal

from sqlalchemy import Engine, text

from tests.banco.apoio import BancoTeste
from trader_ai.coletor.precos import SOBREPOSICAO, coletar_precos
from trader_ai.interfaces import Cotacao, FonteIndisponivel

HOJE = date(2026, 1, 5)


class FonteFalsa:
    def __init__(self, fechamentos: dict[tuple[str, date], str]) -> None:
        self.fechamentos = fechamentos
        self.anos_fora_do_ar: set[int] = set()
        self.pedidos: list[tuple[date, date]] = []

    def cotacoes(self, inicio: date, fim: date) -> Sequence[Cotacao]:
        self.pedidos.append((inicio, fim))
        if inicio.year in self.anos_fora_do_ar:
            raise FonteIndisponivel("HTTP 503 (após 4 tentativas)")
        return [
            Cotacao(t, d, Decimal(v), Decimal(v), Decimal(v), Decimal(v), Decimal("1000"), "falsa")
            for (t, d), v in sorted(self.fechamentos.items())
            if inicio <= d <= fim
        ]


def _fonte() -> FonteFalsa:
    return FonteFalsa(
        {
            ("PETR4", date(2025, 12, 30)): "38.10",
            ("VALE3", date(2025, 12, 30)): "57.00",
            ("PETR4", date(2026, 1, 2)): "38.50",
        }
    )


def _coletar(fonte: FonteFalsa, engine: Engine) -> dict[str, tuple[int, int, int]]:
    resultados = coletar_precos(fonte, "falsa", engine, date(2025, 12, 1), HOJE)
    return {
        r.alvo: (r.resultado.recebidas, r.resultado.novas, r.resultado.alteradas)
        for r in resultados
        if r.resultado
    }


def _um(engine: Engine, sql: str) -> object:
    with engine.connect() as c:
        return c.execute(text(sql)).scalar_one()


def test_uma_coleta_por_ano_e_idempotente(banco: BancoTeste) -> None:
    app = banco.engine("app")
    fonte = _fonte()
    assert _coletar(fonte, app) == {"cotacoes_2025": (2, 2, 0), "cotacoes_2026": (1, 1, 0)}
    assert fonte.pedidos == [(date(2025, 12, 1), date(2025, 12, 31)), (date(2026, 1, 1), HOJE)]
    # 2ª vez: 2025 já está completo (pulado); 2026 recomeça SOBREPOSICAO antes do último pregão.
    fonte.pedidos.clear()
    assert _coletar(fonte, app) == {"cotacoes_2026": (1, 0, 0)}
    assert fonte.pedidos == [(date(2026, 1, 1), HOJE)]  # 02/01 - 7 dias cai antes de 01/01
    assert _um(app, "SELECT count(*) FROM precos_diarios") == 3
    assert _um(
        app, "SELECT fechamento FROM precos_diarios WHERE ticker = 'PETR4' AND data = '2026-01-02'"
    ) == Decimal("38.50")


def test_incremental_no_ano_corrente_usa_sobreposicao(banco: BancoTeste) -> None:
    app = banco.engine("app")
    fonte = _fonte()
    fonte.fechamentos[("PETR4", date(2026, 3, 20))] = "40.00"
    hoje = date(2026, 3, 25)
    coletar_precos(fonte, "falsa", app, date(2026, 1, 1), hoje)
    fonte.pedidos.clear()
    coletar_precos(fonte, "falsa", app, date(2026, 1, 1), hoje)
    assert fonte.pedidos == [(date(2026, 3, 20) - SOBREPOSICAO, hoje)]


def test_ano_que_falhou_e_refeito_na_proxima_execucao(banco: BancoTeste) -> None:
    """Regressão: com um "último pregão" global, o ano que falhou nunca era preenchido."""
    app = banco.engine("app")
    fonte = _fonte()
    fonte.anos_fora_do_ar.add(2025)
    assert _coletar(fonte, app) == {"cotacoes_2026": (1, 1, 0)}
    assert _um(app, "SELECT count(*) FROM coletas WHERE alvo = 'cotacoes_2025' AND status = 'erro'")
    assert _um(app, "SELECT count(*) FROM precos_diarios") == 1
    fonte.anos_fora_do_ar.clear()
    assert _coletar(fonte, app)["cotacoes_2025"] == (2, 2, 0)
    assert _um(app, "SELECT count(*) FROM precos_diarios") == 3


def test_desde_mais_antigo_preenche_o_comeco_do_ano(banco: BancoTeste) -> None:
    """Regressão (code review): carga a partir de dezembro, depois `--desde` em novembro."""
    app = banco.engine("app")
    fonte = _fonte()
    fonte.fechamentos[("PETR4", date(2025, 11, 10))] = "37.00"
    coletar_precos(fonte, "falsa", app, date(2025, 12, 1), HOJE)
    fonte.pedidos.clear()
    coletar_precos(fonte, "falsa", app, date(2025, 11, 1), HOJE)
    assert fonte.pedidos[0] == (date(2025, 11, 1), date(2025, 12, 31))
    assert _um(app, "SELECT count(*) FROM precos_diarios WHERE data = '2025-11-10'") == 1


def test_rodada_em_31_12_nao_fecha_o_ano(banco: BancoTeste) -> None:
    """Regressão (crítico): a coleta de 31/12 chega a 31/12, mas o ano só fecha com uma coleta
    iniciada depois da virada. Anos 2098/2099 para o relógio real (iniciado_em) estar sempre
    antes da virada; o fechamento de anos passados já é coberto pelo teste com 2025."""
    app = banco.engine("app")
    fonte = FonteFalsa({("PETR4", date(2098, 12, 29)): "10.00"})
    coletar_precos(fonte, "falsa", app, date(2098, 12, 1), date(2098, 12, 31))
    assert fonte.pedidos == [(date(2098, 12, 1), date(2098, 12, 31))]
    fonte.fechamentos[("PETR4", date(2098, 12, 30))] = "11.00"  # publicado atrasado
    fonte.pedidos.clear()
    coletar_precos(fonte, "falsa", app, date(2098, 12, 1), date(2099, 1, 2))
    assert fonte.pedidos[0] == (date(2098, 12, 29) - SOBREPOSICAO, date(2098, 12, 31))
    assert _um(app, "SELECT count(*) FROM precos_diarios WHERE data = '2098-12-30'") == 1
