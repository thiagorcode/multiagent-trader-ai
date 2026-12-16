"""Testes da F3.3: nota setorial do Macro pela matriz setor x fator do config real."""

from decimal import Decimal
from pathlib import Path

import pytest

from trader_ai.calculo.macro import (
    VARIAVEL_CENARIO_PARA_COLUNA,
    calcular_choques,
    notas_setoriais,
)
from trader_ai.config import carregar_config, carregar_rubricas

RAIZ = Path(__file__).parents[2] / "config"
CONFIG = carregar_config(RAIZ / "config_carteira.yaml")
MATRIZ = CONFIG.matriz_sensibilidade
PARAMS = CONFIG.nota_setorial_macro

D = Decimal
HOJE = {
    "selic": D("15"),
    "ipca": D("4.5"),
    "cambio": D("5.40"),
    "atividade": D("2"),
    "china": D("4.5"),
    "petroleo": D("65"),
    "minerio": D("100"),
    "risco_fiscal": D("150"),
}


def _notas(**mudancas: Decimal) -> dict[str, Decimal]:
    cenario = HOJE | mudancas
    return {s: n.nota for s, n in notas_setoriais(MATRIZ, PARAMS, HOJE, cenario).items()}


def test_selic_subindo_derruba_construcao_e_varejo_e_ajuda_financeiras() -> None:
    notas = _notas(selic=D("17"))  # +2 p.p. = choque +1
    assert notas["Construcao_Civil"] == notas["Varejo"] == D(3)
    assert notas["Seguradoras"] == D(7)
    assert notas["Bancos"] == D(6)


def test_cenario_igual_a_hoje_da_5_para_todo_setor() -> None:
    assert set(_notas().values()) == {D(5)}


def test_choque_extremo_respeita_1_e_10() -> None:
    resultado = notas_setoriais(MATRIZ, PARAMS, HOJE, HOJE | {"selic": D("25")})
    assert resultado["Varejo"].nota == D(1)
    assert resultado["Varejo"].nota_bruta == D(-5)  # 5 - 2 x 5: auditoria mostra o corte
    assert resultado["Seguradoras"].nota == D(10)


def test_contribuicoes_somam_a_nota_bruta() -> None:
    cenario = HOJE | {"selic": D("13"), "cambio": D("5.94"), "petroleo": D("52")}
    nota = notas_setoriais(MATRIZ, PARAMS, HOJE, cenario)["Petroleo_Gas"]
    # cambio +10% -> choque 1 x sens 2; petroleo -20% -> choque -1 x sens 2; selic sens 0
    assert nota.contribuicoes["cambio"] == D(2)
    assert nota.contribuicoes["petroleo"] == D(-2)
    assert nota.nota_bruta == D(5) + sum(nota.contribuicoes.values())


def test_fator_sem_dado_nos_dois_lados_vira_choque_zero_listado() -> None:
    hoje = {k: v for k, v in HOJE.items() if k != "china"}
    choques = calcular_choques(PARAMS, hoje, hoje | {"selic": D("17")})
    assert choques.sem_dado == ("china",)
    assert choques.por_fator["china"] == 0


def test_fator_so_de_um_lado_e_erro() -> None:
    hoje = {k: v for k, v in HOJE.items() if k != "china"}
    with pytest.raises(ValueError, match="china"):
        calcular_choques(PARAMS, hoje, HOJE)


def test_fator_fora_da_matriz_e_erro() -> None:
    with pytest.raises(ValueError, match="fed_funds"):
        calcular_choques(PARAMS, HOJE | {"fed_funds": D("4")}, HOJE)


def test_relativo_com_hoje_zero_e_erro() -> None:
    with pytest.raises(ValueError, match="petroleo"):
        calcular_choques(PARAMS, HOJE | {"petroleo": D(0)}, HOJE)


def test_unidade_trocada_e_erro() -> None:
    # Dólar em centavos no cenário (540 vs 5.40): choque relativo +990.
    with pytest.raises(ValueError, match="unidade errada"):
        calcular_choques(PARAMS, HOJE, HOJE | {"cambio": D("540")})
    # Selic no cenário em pontos-base (1700 vs 15.0): choque +842.5.
    with pytest.raises(ValueError, match="unidade errada"):
        calcular_choques(PARAMS, HOJE, HOJE | {"selic": D("1700")})


def test_limite_de_choque_nao_pega_selic_em_fracao() -> None:
    # Limite conhecido: Selic 15.0 hoje e 0.17 no cenário dá choque -7.4, abaixo de 10.
    assert calcular_choques(PARAMS, HOJE, HOJE | {"selic": D("0.17")}).por_fator["selic"] == D(
        "-7.415"
    )


def test_todos_os_fatores_sem_dado_e_erro() -> None:
    with pytest.raises(ValueError, match="nenhum fator com dado"):
        calcular_choques(PARAMS, {}, {})


def test_mapa_cobre_as_variaveis_reais_dos_cenarios() -> None:
    rubricas = carregar_rubricas(RAIZ / "rubricas_agentes.yaml")
    variaveis = set(rubricas.cenarios.saida_por_cenario.variaveis)
    assert set(VARIAVEL_CENARIO_PARA_COLUNA) | {"fed_funds"} == variaveis  # fed_funds sem coluna
    assert set(VARIAVEL_CENARIO_PARA_COLUNA.values()) <= set(MATRIZ.colunas)
