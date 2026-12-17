"""Modelo de `config/rubricas_agentes.yaml`: réguas de nota de cada agente.

Valida a ESTRUTURA e os números das réguas (notas 1-10, pesos somando 1, limites de ajuste).
As chaves das faixas (ex.: ">=20%", "15-20%") continuam texto: transformá-las em intervalos
numéricos é parte da aplicação das réguas (F3).
"""

from typing import Any, Literal, Self

from pydantic import Field, PositiveFloat, PositiveInt, model_validator

from trader_ai.config.base import Fracao, Modelo, Nota, exigir_soma_um

Veto = Literal["VETO"]
Faixas = dict[str, Nota | Veto]  # "faixa da métrica" -> nota (ou veto)
Ancoras = dict[Nota, str]  # nota -> descrição do que vale aquela nota


class Subcriterio(Modelo):
    peso: Fracao
    metrica: str | None = None
    metodo: str | None = None
    fonte: str | None = None
    faixas: Faixas | None = None
    faixas_margem: Faixas | None = None
    ancoras: Ancoras | None = None
    complemento: str | None = None
    regra: str | None = None
    nota: str | None = None  # observação em texto (ex.: "peso baixo — ruído no curto prazo")
    premissas_ia: tuple[str, ...] | None = None
    taxa_desconto: str | None = None


class GrupoSubcriterios(Modelo):
    """Conjunto de subcritérios de um agente. Os pesos somam 1."""

    subcriterios: dict[str, Subcriterio] = Field(min_length=1)

    @model_validator(mode="after")
    def _pesos_somam_um(self) -> Self:
        exigir_soma_um(
            (s.peso for s in self.subcriterios.values()), f"pesos de {list(self.subcriterios)}"
        )
        return self


# ---------------------------------------------------------------- contrato e cenários


class ContratoSaida(Modelo):
    # Descrição para o prompt. O contrato executável é um modelo Pydantic em `agentes` (F4).
    campos: dict[str, Any]
    regras: tuple[str, ...]


class SaidaCenario(Modelo):
    horizontes_meses: tuple[PositiveInt, ...] = Field(min_length=1)
    variaveis: tuple[str, ...] = Field(min_length=1)
    probabilidade: str
    narrativa: str
    gatilhos: str


class RubricaCenarios(Modelo):
    entrada: tuple[str, ...]
    saida_por_cenario: SaidaCenario
    regras: tuple[str, ...]


# ---------------------------------------------------------------- agentes de análise


class TesteEstresse(Modelo):
    descricao: str
    nota_pessimista: str
    # Variação do EBITDA (fração) por ponto de sensibilidade da coluna "atividade" da matriz e por
    # ponto de PIB (fração): elasticidade x sensibilidade x delta_pib. Ver calculo.indicadores.
    elasticidade_ebitda_pib: PositiveFloat = Field(le=5)


class RubricaFundamentalista(Modelo):
    empresas_nao_financeiras: GrupoSubcriterios
    bancos: GrupoSubcriterios
    seguradoras: GrupoSubcriterios
    teste_estresse: TesteEstresse
    dados_minimos: tuple[str, ...]
    # fração mínima do peso com régua que precisa ter dado (calculo.fundamentalista)
    fracao_minima_com_dado: Fracao


class PremissasValuation(Modelo):
    """Premissas do preço justo (calculo.valuation). O YAML traz as padrão; a F4 passa outras."""

    premio_risco: float  # sobre o juro real da NTN-B (fração)
    crescimento_minimo: float  # limites do CAGR nominal da receita nos anos 1-5 (fração)
    crescimento_maximo: float

    @model_validator(mode="after")
    def _limites_ordenados(self) -> Self:
        if self.crescimento_minimo > self.crescimento_maximo:
            raise ValueError("crescimento_minimo maior que crescimento_maximo")
        return self


class RubricaValuation(GrupoSubcriterios):
    alertas: tuple[str, ...]
    fracao_minima_com_dado: Fracao
    premissas: PremissasValuation
    minimo_pares: PositiveInt
    minimo_meses_historico: PositiveInt
    margem_armadilha: PositiveFloat


class NotaSetorCalculada(Modelo):
    formula: str
    choque_fator: str


class AjusteEmpresa(Modelo):
    limite: tuple[int, int]
    exemplos_validos: tuple[str, ...]

    @model_validator(mode="after")
    def _limite_contem_zero(self) -> Self:
        inferior, superior = self.limite
        if not inferior <= 0 <= superior:
            raise ValueError(f"limite {list(self.limite)} precisa conter 0 (ajuste nenhum)")
        return self


class RubricaMacro(Modelo):
    nota_setor_calculada: NotaSetorCalculada
    ajuste_empresa_ia: AjusteEmpresa
    ancoras: Ancoras


class RubricaGeopolitica(Modelo):
    exposicao_empresa: tuple[str, ...]
    riscos_ativos: str
    ancoras: Ancoras


class RubricaComportamental(GrupoSubcriterios):
    observacao: str


# ---------------------------------------------------------------- criador e validadores


class RubricaCriador(Modelo):
    passos: tuple[str, ...]
    parte_ia: str


class RubricaValidadorCarteira(Modelo):
    severidades: tuple[Literal["info", "atencao", "critico"], ...]
    checagens: dict[str, str]


class RubricaAnalistaAjustes(Modelo):
    regras: dict[str, str]
    saida: str


class RubricaValidadorOrdens(Modelo):
    formato: str
    perguntas_obrigatorias: dict[str, str]
    parecer: tuple[Literal["aprova", "questiona", "reprova"], ...]
    regra_final: str


# ---------------------------------------------------------------- raiz


class Rubricas(Modelo):
    versao_rubricas: str
    contrato_saida: ContratoSaida
    cenarios: RubricaCenarios
    fundamentalista: RubricaFundamentalista
    valuation: RubricaValuation
    macro: RubricaMacro
    geopolitica: RubricaGeopolitica
    comportamental: RubricaComportamental
    criador: RubricaCriador
    validador_carteira: RubricaValidadorCarteira
    analista_ajustes: RubricaAnalistaAjustes
    validador_ordens: RubricaValidadorOrdens
