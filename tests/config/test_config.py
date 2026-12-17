"""Testes da F1.2: config e réguas carregam válidas e as regras rejeitam erros.

Cada caso inválido parte do YAML real e altera UM campo, para provar uma regra por vez.
"""

import copy
import re
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
import yaml

from trader_ai.config import (
    ErroConfig,
    carregar_config,
    carregar_rubricas,
    validar_config,
    validar_rubricas,
)

RAIZ = Path(__file__).parents[2]
CONFIG = RAIZ / "config" / "config_carteira.yaml"
RUBRICAS = RAIZ / "config" / "rubricas_agentes.yaml"

Dados = dict[str, Any]


@pytest.fixture
def config_bruta() -> Dados:
    dados: Dados = yaml.safe_load(CONFIG.read_text(encoding="utf-8"))
    return dados


@pytest.fixture
def rubricas_brutas() -> Dados:
    dados: Dados = yaml.safe_load(RUBRICAS.read_text(encoding="utf-8"))
    return dados


# ---------------------------------------------------------------- válidos


def test_config_real_e_valida() -> None:
    config = carregar_config(CONFIG)
    assert config.pesos.padrao.fundamentalista == 0.35
    assert config.matriz_sensibilidade.sensibilidade("Varejo", "selic") == -2


def test_rubricas_reais_sao_validas() -> None:
    rubricas = carregar_rubricas(RUBRICAS)
    assert rubricas.macro.ajuste_empresa_ia.limite == (-3, 3)
    assert rubricas.fundamentalista.empresas_nao_financeiras.subcriterios["endividamento"].faixas
    assert (
        rubricas.fundamentalista.empresas_nao_financeiras.subcriterios["endividamento"].faixas[
            ">3.5"
        ]
        == "VETO"
    )


def test_config_e_imutavel() -> None:
    config = carregar_config(CONFIG)
    with pytest.raises(ValueError, match="frozen"):
        config.usuario_id = "outro"  # type: ignore[misc]


# ---------------------------------------------------------------- inválidos: config
# Cada caso: (nome, função que estraga os dados, trecho esperado na mensagem de erro)


def _pesos_nao_somam_um(d: Dados) -> None:
    d["pesos"]["padrao"]["valuation"] = 0.30  # soma vira 1.05


def _min_maior_que_max(d: Dados) -> None:
    d["carteira"]["numero_ativos"] = {"min": 16, "max": 15}


def _matriz_sem_coluna(d: Dados) -> None:
    d["matriz_sensibilidade"]["setores"]["Varejo"] = [-2, -2, -1, 2, 0, 0, 0]  # 7 de 8


def _limites_impossiveis(d: Dados) -> None:
    d["carteira"]["peso_por_ativo"]["max"] = 0.05  # 15 ativos x 5% = 75% < 100%


def _small_cap_acima_do_maximo(d: Dados) -> None:
    d["carteira"]["small_caps"]["peso_por_ativo_max"] = 0.20  # > 15% do teto geral


def _histerese_invertida(d: Dados) -> None:
    d["montagem"]["score_minimo_para_manter"] = 7.0  # > 6.5 para entrar


def _cenarios_nao_somam_um(d: Dados) -> None:
    d["ponderacao_cenarios"]["base"] = 0.5


def _sensibilidade_fora_da_faixa(d: Dados) -> None:
    d["matriz_sensibilidade"]["setores"]["Bancos"][0] = 3


def _chave_digitada_errado(d: Dados) -> None:
    d["carteira"]["peso_max_por_setr"] = d["carteira"].pop("peso_max_por_setor")


def _coluna_sem_escala(d: Dados) -> None:
    del d["nota_setorial_macro"]["fatores"]["risco_fiscal"]


def _fator_a_mais(d: Dados) -> None:
    d["nota_setorial_macro"]["fatores"]["fed_funds"] = {"variacao": "absoluta", "escala": 1}


def _k_zero(d: Dados) -> None:
    d["nota_setorial_macro"]["k"] = 0


def _criterio_faltando(d: Dados) -> None:
    del d["pesos"]["small_cap"]["comportamental"]


def _escala_acoes_sobreposta(d: Dados) -> None:
    d["universo"]["escala_acoes"]["razao_milhares_min"] = 1.0  # < razao_em_acoes_max


CASOS_CONFIG: list[tuple[str, Callable[[Dados], None], str]] = [
    ("pesos não somam 1", _pesos_nao_somam_um, "soma 1.05"),
    ("min maior que max", _min_maior_que_max, "min (16) maior que max (15)"),
    ("matriz sem coluna", _matriz_sem_coluna, "Varejo"),
    ("limites impossíveis", _limites_impossiveis, "limites impossíveis"),
    ("small cap acima do teto", _small_cap_acima_do_maximo, "peso_por_ativo_max"),
    ("histerese invertida", _histerese_invertida, "score_minimo_para_manter"),
    ("cenários não somam 1", _cenarios_nao_somam_um, "ponderacao_cenarios"),
    ("sensibilidade fora de -2..2", _sensibilidade_fora_da_faixa, "less than or equal to 2"),
    ("chave digitada errado", _chave_digitada_errado, "peso_max_por_setr"),
    ("critério faltando", _criterio_faltando, "comportamental"),
    ("coluna da matriz sem escala", _coluna_sem_escala, "faltam ['risco_fiscal']"),
    ("fator sem coluna na matriz", _fator_a_mais, "sobram ['fed_funds']"),
    ("k do macro zero", _k_zero, "greater than 0"),
    ("faixas da escala de ações sobrepostas", _escala_acoes_sobreposta, "faixas fora de ordem"),
]


@pytest.mark.parametrize(
    ("estragar", "trecho"),
    [pytest.param(f, t, id=nome) for nome, f, t in CASOS_CONFIG],
)
def test_config_invalida_e_rejeitada(
    config_bruta: Dados, estragar: Callable[[Dados], None], trecho: str
) -> None:
    dados = copy.deepcopy(config_bruta)
    estragar(dados)
    with pytest.raises(ErroConfig, match=re.escape(trecho)):
        validar_config(dados)


# ---------------------------------------------------------------- inválidos: rubricas


def test_rubrica_pesos_subcriterios_nao_somam_um(rubricas_brutas: Dados) -> None:
    rubricas_brutas["valuation"]["subcriterios"]["multiplo_vs_pares"]["peso"] = 0.10
    with pytest.raises(ErroConfig, match=re.escape("soma 0.9")):
        validar_rubricas(rubricas_brutas)


def test_rubrica_nota_fora_de_1_a_10(rubricas_brutas: Dados) -> None:
    faixas = rubricas_brutas["fundamentalista"]["bancos"]["subcriterios"]["eficiencia"]["faixas"]
    faixas["<40%"] = 11
    with pytest.raises(ErroConfig, match="eficiencia"):
        validar_rubricas(rubricas_brutas)


def test_rubrica_limite_de_ajuste_sem_zero(rubricas_brutas: Dados) -> None:
    rubricas_brutas["macro"]["ajuste_empresa_ia"]["limite"] = [1, 3]
    with pytest.raises(ErroConfig, match="precisa conter 0"):
        validar_rubricas(rubricas_brutas)


# ---------------------------------------------------------------- arquivo


def test_arquivo_inexistente(tmp_path: Path) -> None:
    with pytest.raises(ErroConfig, match="não encontrado"):
        carregar_config(tmp_path / "nao_existe.yaml")


def test_yaml_malformado(tmp_path: Path) -> None:
    ruim = tmp_path / "ruim.yaml"
    ruim.write_text("perfil: [sem fechar\n", encoding="utf-8")
    with pytest.raises(ErroConfig, match="YAML inválido"):
        carregar_config(ruim)
