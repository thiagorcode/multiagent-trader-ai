"""Cadastro dos ativos (config/cadastro_ativos.yaml): todo destino é setor da matriz."""

from datetime import date
from pathlib import Path

import pytest

from trader_ai.cli import main
from trader_ai.config import ErroConfig, carregar_cadastro_ativos, carregar_config
from trader_ai.config.carregar import ARQUIVO_CADASTRO

CONFIG = carregar_config()


def test_arquivo_versionado_e_valido() -> None:
    cadastro = carregar_cadastro_ativos(CONFIG)
    assert cadastro.setor_cvm["Bancos"] == "Bancos"
    assert cadastro.cnpj_por_ticker["CSNA3"].cnpj == "33.042.730/0001-04"
    assert cadastro.cnpj_por_ticker["MBRF3"].inicio_listagem == date(2007, 6, 29)
    qual = cadastro.setor_por_ticker["QUAL3"]
    assert not isinstance(qual, str) and qual.setor is None and "não é seguradora" in qual.motivo


def _copia_com(tmp_path: Path, antes: str, depois: str) -> Path:
    arquivo = tmp_path / "cadastro.yaml"
    texto = ARQUIVO_CADASTRO.read_text(encoding="utf-8")
    assert antes in texto
    arquivo.write_text(texto.replace(antes, depois, 1), encoding="utf-8")
    return arquivo


@pytest.mark.parametrize(
    ("antes", "depois", "erro"),
    [
        ('"Bancos": Bancos', '"Bancos": Banco', "fora da matriz_sensibilidade: ['Banco']"),
        ("KEPL3: Bens_de_Capital", "KEPL3: Maquinas", "['Maquinas']"),
        ("KEPL3:", "kepl3:", "String should match pattern"),
        ("KEPL3: Bens_de_Capital", "KEPL3: { setor: null }", "motivo"),  # sem setor exige motivo
        ("KEPL3: Bens_de_Capital", "KEPL3: null", "setor_por_ticker"),
        ('cnpj: "33.042.730/0001-04"', 'cnpj: "33042730000104"', "String should match pattern"),
    ],
)
def test_destino_fora_da_matriz_ou_formato_errado_e_erro(
    tmp_path: Path, antes: str, depois: str, erro: str
) -> None:
    with pytest.raises(ErroConfig, match=erro.replace("[", r"\[").replace("]", r"\]")):
        carregar_cadastro_ativos(CONFIG, _copia_com(tmp_path, antes, depois))


def test_validar_config_falha_com_cadastro_invalido(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    ruim = _copia_com(tmp_path, '"Bancos": Bancos', '"Bancos": Banco')
    assert main(["validar-config", "--cadastro", str(ruim)]) == 1
    assert "setores fora da matriz_sensibilidade: ['Banco']" in capsys.readouterr().err
