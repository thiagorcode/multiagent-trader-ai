"""Ligação CNPJ da CVM -> conglomerado do IF.data (config/bancos_ifdata.yaml)."""

import pytest

from trader_ai.config import ErroConfig, carregar_bancos_ifdata
from trader_ai.config.carregar import validar_bancos_ifdata


def test_arquivo_versionado_e_valido_e_tem_os_grandes() -> None:
    ligacao = {b.cnpj: b.conglomerado for b in carregar_bancos_ifdata().bancos}
    assert ligacao["60.872.504/0001-23"] == "C0080099"  # Itaú: o líder é a própria holding
    assert ligacao["00.000.000/0001-91"] == "C0080329"  # Banco do Brasil


@pytest.mark.parametrize(
    "bancos",
    [
        [{"cnpj": "60872504000123", "conglomerado": "C0080099", "evidencia": "x"}],
        [{"cnpj": "60.872.504/0001-23", "conglomerado": "60872504", "evidencia": "x"}],
        [
            {"cnpj": "90.400.888/0001-42", "conglomerado": "C0080185", "evidencia": "Santander"},
            {"cnpj": "62.307.848/0001-15", "conglomerado": "C0080185", "evidencia": "RCI"},
        ],
    ],
)
def test_formato_errado_ou_controlada_repetindo_conglomerado_e_erro(
    bancos: list[dict[str, str]],
) -> None:
    with pytest.raises(ErroConfig):
        validar_bancos_ifdata({"versao": 1, "bancos": bancos})
