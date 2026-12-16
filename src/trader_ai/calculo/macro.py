"""Nota setorial do agente Macro (rubrica `macro.nota_setor_calculada`).

nota do setor = 5 + k x soma(sensibilidade(setor, fator) x choque(fator)), limitada a 1..10.

choque(fator) compara o valor de hoje com o do cenário, na escala do config
(`nota_setorial_macro`): absoluta = (cenário - hoje) / escala; relativa = (cenário / hoje - 1) /
escala. Taxas em %/p.p., como no banco (SGS, Focus): Selic de 15.0 para 17.0 com escala 2 ->
choque +1; Varejo (sensibilidade -2) perde 2 pontos com k = 1.

Valores chegam em dicts chave = coluna da matriz. Fator ausente nos dois lados -> choque 0 e
listado em `sem_dado` (não inventamos número); presente só de um lado ou coluna desconhecida ->
ValueError. Todos os fatores sem dado ou |choque| > CHOQUE_MAX (unidade trocada grosseira, ex.:
dólar 5.40 vs 540) -> ValueError: montagem errada não pode virar nota neutra.

Os cenários usam outros nomes de variável: traduza com VARIAVEL_CENARIO_PARA_COLUNA. Hoje `china`
não tem variável nos cenários (sempre sem dado) e `fed_funds` não tem coluna.
"""

from collections.abc import Mapping
from dataclasses import dataclass
from decimal import Decimal

from trader_ai.calculo.indicadores import COLUNA_MATRIZ_PIB
from trader_ai.config.carteira import MatrizSensibilidade, NotaSetorialMacro

NOTA_NEUTRA = Decimal(5)
NOTA_MIN = Decimal(1)
NOTA_MAX = Decimal(10)
# 10 unidades de choque (ex.: Selic +20 p.p.) é implausível.
# shortcut: só pega erro de unidade grosseiro (Selic 15.0 vs 0.17 dá -7.4 e passa), checar
# faixa por fator quando os cenários vierem do estrategista.
CHOQUE_MAX = Decimal(10)

# Variável do estrategista de cenários (rubricas_agentes.yaml) -> coluna da matriz.
VARIAVEL_CENARIO_PARA_COLUNA = {
    "selic": "selic",
    "ipca": "ipca",
    "usd_brl": "cambio",
    "pib": COLUNA_MATRIZ_PIB,
    "brent": "petroleo",
    "minerio": "minerio",
    "risco_fiscal": "risco_fiscal",
}


@dataclass(frozen=True)
class Choques:
    """Choque padronizado por coluna (0 nas sem dado) e as colunas sem dado."""

    por_fator: dict[str, Decimal]
    sem_dado: tuple[str, ...]


@dataclass(frozen=True)
class NotaSetorial:
    """Nota auditável: soma das contribuições + 5 = nota_bruta; nota = nota_bruta em 1..10."""

    setor: str
    nota: Decimal
    nota_bruta: Decimal
    contribuicoes: dict[str, Decimal]  # k x sensibilidade x choque, por fator
    choques: dict[str, Decimal]
    sem_dado: tuple[str, ...]


def calcular_choques(
    parametros: NotaSetorialMacro,
    hoje: Mapping[str, Decimal],
    cenario: Mapping[str, Decimal],
) -> Choques:
    desconhecidas = sorted((set(hoje) | set(cenario)) - set(parametros.fatores))
    if desconhecidas:
        raise ValueError(f"fatores fora da matriz: {desconhecidas}")
    por_fator: dict[str, Decimal] = {}
    sem_dado: list[str] = []
    for fator, regra in parametros.fatores.items():
        if fator not in hoje and fator not in cenario:
            por_fator[fator] = Decimal(0)
            sem_dado.append(fator)
            continue
        if fator not in hoje or fator not in cenario:
            lado = "hoje" if fator not in hoje else "cenário"
            raise ValueError(f"fator {fator!r} sem valor de {lado}")
        atual, futuro = hoje[fator], cenario[fator]
        if regra.variacao == "absoluta":
            variacao = futuro - atual
        elif atual > 0:
            variacao = futuro / atual - 1
        else:
            raise ValueError(f"fator {fator!r} relativo com valor de hoje <= 0: {atual}")
        choque = variacao / regra.escala
        if abs(choque) > CHOQUE_MAX:
            raise ValueError(
                f"fator {fator!r} com choque {choque} (hoje {atual}, cenário {futuro}): "
                "unidade errada?"
            )
        por_fator[fator] = choque
    if len(sem_dado) == len(parametros.fatores):
        raise ValueError("nenhum fator com dado: hoje e cenário vazios")
    return Choques(por_fator, tuple(sem_dado))


def nota_setorial(
    matriz: MatrizSensibilidade,
    parametros: NotaSetorialMacro,
    setor: str,
    choques: Choques,
) -> NotaSetorial:
    contribuicoes = {
        fator: parametros.k * matriz.sensibilidade(setor, fator) * choque
        for fator, choque in choques.por_fator.items()
    }
    bruta = NOTA_NEUTRA + sum(contribuicoes.values(), Decimal(0))
    return NotaSetorial(
        setor=setor,
        nota=min(max(bruta, NOTA_MIN), NOTA_MAX),
        nota_bruta=bruta,
        contribuicoes=contribuicoes,
        choques=choques.por_fator,
        sem_dado=choques.sem_dado,
    )


def notas_setoriais(
    matriz: MatrizSensibilidade,
    parametros: NotaSetorialMacro,
    hoje: Mapping[str, Decimal],
    cenario: Mapping[str, Decimal],
) -> dict[str, NotaSetorial]:
    """Nota de todos os setores da matriz para um cenário."""
    choques = calcular_choques(parametros, hoje, cenario)
    return {s: nota_setorial(matriz, parametros, s, choques) for s in matriz.setores}
