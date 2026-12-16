"""Caso de uso coletar_indices contra um banco real e uma fonte falsa (sem internet)."""

from collections.abc import Sequence
from datetime import date
from decimal import Decimal

from sqlalchemy import Engine, text

from tests.banco.apoio import BancoTeste
from trader_ai.coletor.indices import coletar_indices
from trader_ai.interfaces import FonteIndisponivel, IndiceB3, ParticipacaoIndice

HOJE = date(2026, 12, 15)


class FonteFalsa:
    def __init__(self) -> None:
        self.pesos = {
            IndiceB3.IBOV: {"PETR4": "60", "VALE3": "40"},
            IndiceB3.IDIV: {"TAEE11": "100"},
        }
        self.fora_do_ar: set[IndiceB3] = set()

    def composicao(self, indice: IndiceB3) -> Sequence[ParticipacaoIndice]:
        if indice in self.fora_do_ar:
            raise FonteIndisponivel("HTTP 503 (após 4 tentativas)")
        return [
            ParticipacaoIndice(indice, HOJE, t, Decimal(p), 1000, "falsa")
            for t, p in self.pesos[indice].items()
        ]


def _coletar(fonte: FonteFalsa, engine: Engine) -> dict[str, tuple[int, int, int] | str]:
    return {
        r.alvo: (r.resultado.recebidas, r.resultado.novas, r.resultado.alteradas)
        if r.resultado
        else str(r.erro)
        for r in coletar_indices(fonte, "falsa", engine, [IndiceB3.IBOV, IndiceB3.IDIV], HOJE)
    }


def _um(engine: Engine, sql: str) -> object:
    with engine.connect() as c:
        return c.execute(text(sql)).scalar_one()


def test_rodar_duas_vezes_no_dia_nao_duplica_e_conta_mudanca(banco: BancoTeste) -> None:
    app = banco.engine("app")
    fonte = FonteFalsa()
    assert _coletar(fonte, app) == {"composicao_ibov": (2, 2, 0), "composicao_idiv": (1, 1, 0)}
    fonte.pesos[IndiceB3.IBOV] = {"PETR4": "61", "VALE3": "39"}  # B3 republicou a carteira
    assert _coletar(fonte, app) == {"composicao_ibov": (2, 0, 2), "composicao_idiv": (1, 0, 0)}
    assert _um(app, "SELECT count(*) FROM composicao_indices") == 3
    assert _um(app, "SELECT participacao FROM composicao_indices WHERE ticker = 'PETR4'") == 61


def test_indice_fora_do_ar_nao_derruba_os_outros(banco: BancoTeste) -> None:
    app = banco.engine("app")
    fonte = FonteFalsa()
    fonte.fora_do_ar.add(IndiceB3.IBOV)
    r = _coletar(fonte, app)
    assert "503" in str(r["composicao_ibov"]) and r["composicao_idiv"] == (1, 1, 0)
    assert _um(
        app, "SELECT count(*) FROM coletas WHERE alvo = 'composicao_ibov' AND status = 'erro'"
    )
