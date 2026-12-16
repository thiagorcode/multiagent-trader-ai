"""Leitura dos YAMLs de configuração com validação."""

from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel, ValidationError

from trader_ai.config.bancos import BancosIfData
from trader_ai.config.cadastro_ativos import CadastroAtivos
from trader_ai.config.carteira import ConfigCarteira
from trader_ai.config.rubricas import Rubricas

PASTA_CONFIG = Path("config")
ARQUIVO_CONFIG = PASTA_CONFIG / "config_carteira.yaml"
ARQUIVO_RUBRICAS = PASTA_CONFIG / "rubricas_agentes.yaml"
ARQUIVO_BANCOS = PASTA_CONFIG / "bancos_ifdata.yaml"
ARQUIVO_CADASTRO = PASTA_CONFIG / "cadastro_ativos.yaml"


class ErroConfig(Exception):
    """Config ausente, YAML malformado ou conteúdo que viola as regras."""


def _ler_yaml(caminho: Path) -> dict[str, Any]:
    try:
        texto = caminho.read_text(encoding="utf-8")
    except FileNotFoundError as e:
        raise ErroConfig(f"{caminho}: arquivo não encontrado") from e
    try:
        # safe_load só cria tipos simples (dict, list, str, número). yaml.load completo
        # pode instanciar objetos Python arbitrários: risco de execução de código.
        dados = yaml.safe_load(texto)
    except yaml.YAMLError as e:
        raise ErroConfig(f"{caminho}: YAML inválido\n{e}") from e
    if not isinstance(dados, dict):
        raise ErroConfig(f"{caminho}: esperado um mapeamento no topo do arquivo")
    return dados


def _validar[M: BaseModel](modelo: type[M], dados: dict[str, Any], origem: str) -> M:
    try:
        return modelo.model_validate(dados)
    except ValidationError as e:
        raise ErroConfig(f"{origem}: {e.error_count()} erro(s) de validação\n{e}") from e


def validar_config(dados: dict[str, Any], origem: str = "config") -> ConfigCarteira:
    return _validar(ConfigCarteira, dados, origem)


def validar_rubricas(dados: dict[str, Any], origem: str = "rubricas") -> Rubricas:
    return _validar(Rubricas, dados, origem)


def carregar_config(caminho: Path = ARQUIVO_CONFIG) -> ConfigCarteira:
    return validar_config(_ler_yaml(caminho), str(caminho))


def carregar_rubricas(caminho: Path = ARQUIVO_RUBRICAS) -> Rubricas:
    return validar_rubricas(_ler_yaml(caminho), str(caminho))


def validar_bancos_ifdata(dados: dict[str, Any], origem: str = "bancos") -> BancosIfData:
    return _validar(BancosIfData, dados, origem)


def carregar_bancos_ifdata(caminho: Path = ARQUIVO_BANCOS) -> BancosIfData:
    return validar_bancos_ifdata(_ler_yaml(caminho), str(caminho))


def carregar_cadastro_ativos(
    config: ConfigCarteira, caminho: Path = ARQUIVO_CADASTRO
) -> CadastroAtivos:
    """Lê o cadastro e confere contra a matriz da config: todo destino precisa ser um setor dela."""
    cadastro = _validar(CadastroAtivos, _ler_yaml(caminho), str(caminho))
    if fora := cadastro.destinos_fora_da_matriz(config.matriz_sensibilidade.setores):
        raise ErroConfig(f"{caminho}: setores fora da matriz_sensibilidade: {fora}")
    return cadastro
