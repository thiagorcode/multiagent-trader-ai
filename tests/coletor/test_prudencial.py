"""Caso de uso coletar_prudencial contra um banco real e uma fonte falsa (sem internet)."""

from collections.abc import Sequence
from datetime import date
from decimal import Decimal

from sqlalchemy import Engine, text

from tests.banco.apoio import BancoTeste
from trader_ai.coletor.prudencial import _fins_de_trimestre, coletar_prudencial
from trader_ai.interfaces import FonteIndisponivel, IndicadorPrudencial, MetricaPrudencial

HOJE = date(2026, 12, 16)
BASILEIA = MetricaPrudencial.INDICE_BASILEIA


class FonteFalsa:
    def __init__(self, publicados: set[date]) -> None:
        self.publicados = publicados
        self.valor = Decimal("0.165")
        self.fora_do_ar: set[date] = set()
        self.pedidos: list[date] = []

    def indicadores(self, fim_trimestre: date) -> Sequence[IndicadorPrudencial]:
        self.pedidos.append(fim_trimestre)
        if fim_trimestre in self.fora_do_ar:
            raise FonteIndisponivel("HTTP 503 (após 4 tentativas)")
        if fim_trimestre not in self.publicados:
            return []
        return [IndicadorPrudencial("C0080099", fim_trimestre, BASILEIA, self.valor, "falsa")]


def _coletar(fonte: FonteFalsa, engine: Engine, n: int = 2) -> dict[str, tuple[int, int, int]]:
    return {
        r.alvo: (r.resultado.recebidas, r.resultado.novas, r.resultado.alteradas)
        if r.resultado
        else (-1, -1, -1)
        for r in coletar_prudencial(fonte, "falsa", engine, n, HOJE)
    }


def _um(engine: Engine, sql: str) -> object:
    with engine.connect() as c:
        return c.execute(text(sql)).scalar_one()


def test_fins_de_trimestre() -> None:
    assert _fins_de_trimestre(HOJE, 3) == [date(2026, 9, 30), date(2026, 6, 30), date(2026, 3, 31)]
    assert _fins_de_trimestre(date(2026, 1, 1), 1) == [date(2025, 12, 31)]


def test_rodar_duas_vezes_nao_duplica_e_revisao_e_atualizada(banco: BancoTeste) -> None:
    app = banco.engine("app")
    fonte = FonteFalsa({date(2026, 9, 30), date(2026, 6, 30)})
    assert _coletar(fonte, app) == {"ifdata:202609": (1, 1, 0), "ifdata:202606": (1, 1, 0)}
    assert _coletar(fonte, app) == {"ifdata:202609": (1, 0, 0), "ifdata:202606": (1, 0, 0)}
    fonte.valor = Decimal("0.17")
    assert _coletar(fonte, app)["ifdata:202609"] == (1, 0, 1)
    assert _um(app, "SELECT count(*) FROM indicadores_prudenciais") == 2


def test_trimestre_recente_nao_publicado_e_pulado(banco: BancoTeste) -> None:
    app = banco.engine("app")
    fonte = FonteFalsa({date(2026, 6, 30), date(2026, 3, 31)})
    assert _coletar(fonte, app) == {
        "ifdata:202609": (0, 0, 0),
        "ifdata:202606": (1, 1, 0),
        "ifdata:202603": (1, 1, 0),
    }


def test_buraco_no_meio_da_serie_e_erro(banco: BancoTeste) -> None:
    app = banco.engine("app")
    fonte = FonteFalsa({date(2026, 9, 30), date(2026, 3, 31)})
    assert _coletar(fonte, app, n=3)["ifdata:202606"] == (-1, -1, -1)
    assert _um(app, "SELECT count(*) FROM coletas WHERE alvo = 'ifdata:202606'") == 1


def test_falha_parcial_nao_derruba_os_outros(banco: BancoTeste) -> None:
    app = banco.engine("app")
    fonte = FonteFalsa({date(2026, 9, 30), date(2026, 6, 30)})
    fonte.fora_do_ar.add(date(2026, 9, 30))
    assert _coletar(fonte, app) == {"ifdata:202609": (-1, -1, -1), "ifdata:202606": (1, 1, 0)}
    assert _um(app, "SELECT count(*) FROM coletas WHERE status = 'erro'") == 1
