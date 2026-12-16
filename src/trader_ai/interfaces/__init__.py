"""Portas (interfaces) entre o núcleo e o mundo externo, e os objetos de valor que as cruzam.

Não depende de nenhum outro módulo do projeto. Adaptadores (coletor) implementam as portas;
o núcleo (calculo, carteira, agentes) depende só delas.
"""

from trader_ai.interfaces.dados import (
    AtivoUniverso,
    CodigoNegociacao,
    Cotacao,
    EmpresaCadastro,
    ExpectativaAnual,
    IndicadorFocus,
    IndicadorMacro,
    IndicadorPrudencial,
    IndiceB3,
    LinhaDemonstrativo,
    MetricaPrudencial,
    ParticipacaoIndice,
    PontoBenchmark,
    PontoMacro,
    Provento,
    TipoProvento,
)
from trader_ai.interfaces.fontes import (
    ErroFonte,
    FonteBalancos,
    FonteBenchmarks,
    FonteCadastro,
    FonteCodigosNegociacao,
    FonteExpectativas,
    FonteIndices,
    FonteIndisponivel,
    FonteMacro,
    FontePrecos,
    FonteProventos,
    FontePrudencial,
    IndicadorNaoSuportado,
)
from trader_ai.interfaces.modelo_ia import ModeloIA, RespostaIA

__all__ = [
    "AtivoUniverso",
    "CodigoNegociacao",
    "Cotacao",
    "EmpresaCadastro",
    "ErroFonte",
    "ExpectativaAnual",
    "FonteBalancos",
    "FonteBenchmarks",
    "FonteCadastro",
    "FonteCodigosNegociacao",
    "FonteExpectativas",
    "FonteIndices",
    "FonteIndisponivel",
    "FonteMacro",
    "FontePrecos",
    "FonteProventos",
    "FontePrudencial",
    "IndicadorFocus",
    "IndicadorMacro",
    "IndicadorNaoSuportado",
    "IndicadorPrudencial",
    "IndiceB3",
    "LinhaDemonstrativo",
    "MetricaPrudencial",
    "ModeloIA",
    "ParticipacaoIndice",
    "PontoBenchmark",
    "PontoMacro",
    "Provento",
    "RespostaIA",
    "TipoProvento",
]
