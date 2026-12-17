"""`trader atualizar-diario`: com todas as fontes falhando, tenta cada alvo e devolve 1."""

from datetime import date
from typing import Any

import httpx
import pytest
from sqlalchemy import text

from tests.banco.apoio import BancoTeste
from trader_ai.cli import main
from trader_ai.coletor import http


class ClienteQueFalha(http.ClienteHttp):
    def __init__(self, timeout_s: float = 30.0, **_: Any) -> None:
        super().__init__(timeout_s, transporte=httpx.MockTransport(lambda _: httpx.Response(400)))


def test_fonte_fora_nao_impede_as_outras_etapas(
    banco: BancoTeste, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("DATABASE_URL", banco.url_app)
    monkeypatch.setattr(http, "ClienteHttp", ClienteQueFalha)
    assert main(["atualizar-diario"]) == 1
    with banco.engine("app").connect() as c:
        alvos = set(c.execute(text("SELECT alvo FROM coletas WHERE status = 'erro'")).scalars())
    # 6 anos de preços, 3 composições, 7 séries do SGS, NTN-B e 4 benchmarks: todos tentados;
    # a conferência de calendário passa (banco vazio)
    assert len(alvos) == 21
    ano = date.today().year
    esperados = {f"cotacoes_{ano}", "composicao_smll", "cdi_diario", "ntnb_juro_real_longo"}
    assert esperados | {"benchmark_cdi"} <= alvos
    saida = capsys.readouterr().out
    assert "1 ok, 21 com erro" in saida
    assert "pendente: proventos" in saida and "pendente: aluguel" in saida
