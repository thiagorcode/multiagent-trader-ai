"""Teste de fumaça: o pacote está instalado e cada módulo da arquitetura é importável."""

import importlib

import pytest

MODULOS = [
    "config",
    "interfaces",
    "coletor",
    "calculo",
    "agentes",
    "carteira",
    "performance",
    "dashboard",
]


@pytest.mark.parametrize("modulo", MODULOS)
def test_modulo_importavel(modulo: str) -> None:
    pacote = importlib.import_module(f"trader_ai.{modulo}")
    # A docstring documenta a responsabilidade e as dependências permitidas do módulo.
    assert pacote.__doc__, f"trader_ai.{modulo} precisa de docstring com sua responsabilidade"
