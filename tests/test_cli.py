"""O comando `trader validar-config` devolve 0 com config válida e 1 com inválida."""

from pathlib import Path

import pytest

from trader_ai.cli import main

RAIZ = Path(__file__).parents[1]
CONFIG = RAIZ / "config" / "config_carteira.yaml"
RUBRICAS = RAIZ / "config" / "rubricas_agentes.yaml"


def test_validar_config_ok(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["validar-config", "--config", str(CONFIG), "--rubricas", str(RUBRICAS)]) == 0
    assert "25 setores x 8 fatores" in capsys.readouterr().out


def test_validar_config_invalida(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    ruim = tmp_path / "config.yaml"
    ruim.write_text(CONFIG.read_text(encoding="utf-8").replace("0.35", "0.45", 1), encoding="utf-8")
    assert main(["validar-config", "--config", str(ruim), "--rubricas", str(RUBRICAS)]) == 1
    assert "pesos dos critérios" in capsys.readouterr().err


def test_validar_config_com_regua_invalida(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    ruim = tmp_path / "rubricas.yaml"
    texto = RUBRICAS.read_text(encoding="utf-8").replace('"15-20%": 8', '"15-19%": 8')
    ruim.write_text(texto, encoding="utf-8")
    assert main(["validar-config", "--config", str(CONFIG), "--rubricas", str(ruim)]) == 1
    assert "rentabilidade.faixas: buraco entre" in capsys.readouterr().err
