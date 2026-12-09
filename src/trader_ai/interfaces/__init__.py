"""Portas (interfaces) entre o núcleo e o mundo externo, e os objetos de valor que as cruzam.

Não depende de nenhum outro módulo do projeto. Adaptadores (coletor) implementam as portas;
o núcleo (calculo, carteira, agentes) depende só delas.
"""

from trader_ai.interfaces.dados import (
    Cotacao,
    IndicadorMacro,
    LinhaDemonstrativo,
    PontoMacro,
    Provento,
    TipoProvento,
)
from trader_ai.interfaces.fontes import (
    ErroFonte,
    FonteBalancos,
    FonteIndisponivel,
    FonteMacro,
    FontePrecos,
    FonteProventos,
    IndicadorNaoSuportado,
)
from trader_ai.interfaces.modelo_ia import ModeloIA, RespostaIA

__all__ = [
    "Cotacao",
    "ErroFonte",
    "FonteBalancos",
    "FonteIndisponivel",
    "FonteMacro",
    "FontePrecos",
    "FonteProventos",
    "IndicadorMacro",
    "IndicadorNaoSuportado",
    "LinhaDemonstrativo",
    "ModeloIA",
    "PontoMacro",
    "Provento",
    "RespostaIA",
    "TipoProvento",
]
