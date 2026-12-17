"""Modelo de `config/config_carteira.yaml`: perfil, limites, pesos, vetos, cadência e matriz."""

import math
from decimal import Decimal
from typing import Literal, Self

from pydantic import Field, PositiveFloat, PositiveInt, model_validator

from trader_ai.config.base import Fracao, Modelo, Nota, Sensibilidade, exigir_soma_um

# ---------------------------------------------------------------- 1. perfil


class Perfil(Modelo):
    horizonte_anos: PositiveInt
    tolerancia_risco: Literal["conservadora", "moderada", "arrojada"]
    objetivo: Literal["crescimento", "dividendos", "crescimento_com_dividendos"]
    aporte_mensal_brl: float = Field(ge=0)
    setores_excluidos: tuple[str, ...]
    tickers_excluidos: tuple[str, ...]


# ---------------------------------------------------------------- 2. regras da carteira


class IntervaloInt(Modelo):
    min: PositiveInt
    max: PositiveInt

    @model_validator(mode="after")
    def _min_ate_max(self) -> Self:
        if self.min > self.max:
            raise ValueError(f"min ({self.min}) maior que max ({self.max})")
        return self


class IntervaloFracao(Modelo):
    min: Fracao
    max: Fracao

    @model_validator(mode="after")
    def _min_ate_max(self) -> Self:
        if self.min > self.max:
            raise ValueError(f"min ({self.min}) maior que max ({self.max})")
        return self


class SmallCaps(Modelo):
    peso_total_max: Fracao
    peso_por_ativo_max: Fracao


class RegrasCarteira(Modelo):
    classes_permitidas: tuple[Literal["acoes", "fiis", "etfs"], ...] = Field(min_length=1)
    numero_ativos: IntervaloInt
    peso_por_ativo: IntervaloFracao
    peso_max_por_setor: Fracao
    small_caps: SmallCaps
    banda_rebalanceamento: Fracao
    custos_e_impostos: bool

    @model_validator(mode="after")
    def _limites_coerentes(self) -> Self:
        peso = self.peso_por_ativo
        if self.small_caps.peso_por_ativo_max > peso.max:
            raise ValueError(
                f"small_caps.peso_por_ativo_max ({self.small_caps.peso_por_ativo_max}) "
                f"maior que peso_por_ativo.max ({peso.max})"
            )
        if self.peso_max_por_setor < peso.min:
            raise ValueError(
                f"peso_max_por_setor ({self.peso_max_por_setor}) menor que peso_por_ativo.min "
                f"({peso.min}): nenhum ativo caberia num setor"
            )
        # Viabilidade: precisa existir uma quantidade n de ativos, dentro de numero_ativos,
        # cujos pesos possam somar 100%:  n * peso.min <= 1 <= n * peso.max.
        # Ex.: 10 ativos com máximo de 5% cada somam no máximo 50%: carteira impossível.
        #   n >= 1 / peso.max  (poucos ativos não chegam a 100%)
        #   n <= 1 / peso.min  (muitos ativos passam de 100%)
        eps = 1e-9  # evita que 1 / 0.05 = 20.000000000000004 vire 21 no ceil
        precisa_ao_menos = math.ceil(1 / peso.max - eps) if peso.max > 0 else math.inf
        cabe_no_maximo = math.floor(1 / peso.min + eps) if peso.min > 0 else math.inf
        n_min = max(self.numero_ativos.min, precisa_ao_menos)
        n_max = min(self.numero_ativos.max, cabe_no_maximo)
        if n_min > n_max:
            raise ValueError(
                f"limites impossíveis: com {self.numero_ativos.min}-{self.numero_ativos.max} "
                f"ativos e peso entre {peso.min} e {peso.max}, os pesos não somam 100%"
            )
        return self


# ---------------------------------------------------------------- 3. universo


class AdtvMinimo(Modelo):
    large_mid: PositiveFloat
    small_cap: PositiveFloat


class Liquidez(Modelo):
    adtv_minimo_brl: AdtvMinimo
    janela_dias: PositiveInt


class EscalaAcoes(Modelo):
    """Faixas da razão (quantidade teórica B3 / ações em circulação da CVM) que decidem a unidade
    da composição do capital da CVM, publicada sem unidade (ações ou milhares)."""

    # free float / circulação; o máximo passa de 1 para tolerar a defasagem entre o último ITR e
    # a carteira do índice (ações emitidas depois)
    razao_em_acoes_min: Decimal = Field(gt=0)
    razao_em_acoes_max: Decimal = Field(gt=0)
    razao_milhares_min: Decimal = Field(gt=0)  # a partir daqui, a CVM está em milhares (x1000)

    @model_validator(mode="after")
    def _faixas_em_ordem(self) -> Self:
        if not self.razao_em_acoes_min < self.razao_em_acoes_max < self.razao_milhares_min:
            raise ValueError(
                "faixas fora de ordem: exige razao_em_acoes_min < razao_em_acoes_max"
                " < razao_milhares_min"
            )
        return self


class Universo(Modelo):
    base: tuple[str, ...] = Field(min_length=1)
    liquidez: Liquidez
    definicao_small_cap: str
    historico_minimo_listagem_anos: int = Field(ge=0)
    escala_acoes: EscalaAcoes


# ---------------------------------------------------------------- 4. pesos


class PesosCriterios(Modelo):
    """Peso de cada agente de análise no score. Os cinco campos são obrigatórios e somam 1."""

    fundamentalista: Fracao
    valuation: Fracao
    macro: Fracao
    geopolitica: Fracao
    comportamental: Fracao

    @model_validator(mode="after")
    def _soma_um(self) -> Self:
        exigir_soma_um(self.model_dump().values(), "pesos dos critérios")
        return self


class Pesos(Modelo):
    padrao: PesosCriterios
    small_cap: PesosCriterios


class PonderacaoCenarios(Modelo):
    base: Fracao
    otimista: Fracao
    pessimista: Fracao

    @model_validator(mode="after")
    def _soma_um(self) -> Self:
        exigir_soma_um(self.model_dump().values(), "ponderacao_cenarios")
        return self


# ---------------------------------------------------------------- 5. vetos


class PrejuizoRecente(Modelo):
    anos: PositiveInt
    max_anos_com_prejuizo: int = Field(ge=0)

    @model_validator(mode="after")
    def _coerente(self) -> Self:
        if self.max_anos_com_prejuizo > self.anos:
            raise ValueError(
                f"max_anos_com_prejuizo ({self.max_anos_com_prejuizo}) "
                f"maior que a janela de anos ({self.anos})"
            )
        return self


class Vetos(Modelo):
    nota_fundamentalista_min: Nota
    nota_cenario_pessimista_min: Nota
    divida_liquida_ebitda_max: PositiveFloat
    prejuizo_em_anos_recentes: PrejuizoRecente
    eventos_desqualificantes: tuple[str, ...]


# ---------------------------------------------------------------- 6. montagem


class Montagem(Modelo):
    score_minimo_para_entrar: float = Field(ge=1, le=10)
    score_minimo_para_manter: float = Field(ge=1, le=10)
    diferenca_minima_para_troca: PositiveFloat
    metodo_peso: Literal["proporcional_ao_excesso"]
    redistribuir_excesso_dos_limites: bool
    desempate: tuple[str, ...]

    @model_validator(mode="after")
    def _histerese(self) -> Self:
        # Histerese: a régua de saída tem que ser mais baixa que a de entrada,
        # senão um ativo entraria e já estaria abaixo do mínimo para ficar.
        if self.score_minimo_para_manter > self.score_minimo_para_entrar:
            raise ValueError(
                f"score_minimo_para_manter ({self.score_minimo_para_manter}) maior que "
                f"score_minimo_para_entrar ({self.score_minimo_para_entrar})"
            )
        return self


# ---------------------------------------------------------------- 7. cadência


class Gatilho(Modelo):
    quando: str
    tipo: Literal["completa", "parcial"]


class Cadencia(Modelo):
    mensal: Gatilho
    pos_copom: Gatilho
    benchmarks: tuple[str, ...] = Field(min_length=1)
    carteira_simulada_valor_inicial_brl: PositiveFloat


# ---------------------------------------------------------------- 8 e 9. agentes e fatores


class Agente(Modelo):
    id: str


class Fator(Modelo):
    indicador: str
    fonte: str


class Fatores(Modelo):
    brasil: dict[str, Fator]
    mundo: dict[str, Fator]


# ---------------------------------------------------------------- 10. matriz


class MatrizSensibilidade(Modelo):
    """Matriz setor x fator. Cada setor tem exatamente uma nota (-2 a +2) por coluna."""

    colunas: tuple[str, ...] = Field(min_length=1)
    setores: dict[str, tuple[Sensibilidade, ...]] = Field(min_length=1)

    @model_validator(mode="after")
    def _matriz_completa(self) -> Self:
        repetidas = sorted({c for c in self.colunas if self.colunas.count(c) > 1})
        if repetidas:
            raise ValueError(f"colunas repetidas: {repetidas}")
        n = len(self.colunas)
        erradas = {s: len(v) for s, v in self.setores.items() if len(v) != n}
        if erradas:
            raise ValueError(f"setores sem as {n} colunas {list(self.colunas)}: {erradas}")
        return self

    def sensibilidade(self, setor: str, fator: str) -> int:
        """Nota do setor para o fator. KeyError/ValueError se não existir."""
        return self.setores[setor][self.colunas.index(fator)]


# ---------------------------------------------------------------- 11. nota setorial do macro


class ChoqueFator(Modelo):
    """Como medir o choque de um fator: (cenário - hoje) / escala, absoluto ou relativo."""

    variacao: Literal["absoluta", "relativa"]
    escala: Decimal = Field(gt=0)


class NotaSetorialMacro(Modelo):
    """Parâmetros de 5 + k x soma(sensibilidade x choque). Uma entrada por coluna da matriz."""

    k: Decimal = Field(gt=0)
    fatores: dict[str, ChoqueFator] = Field(min_length=1)


# ---------------------------------------------------------------- raiz


class ConfigCarteira(Modelo):
    versao_config: str
    usuario_id: str
    perfil: Perfil
    carteira: RegrasCarteira
    universo: Universo
    pesos: Pesos
    ponderacao_cenarios: PonderacaoCenarios
    usar_ajuste_confianca: bool
    vetos: Vetos
    montagem: Montagem
    cadencia: Cadencia
    agentes: tuple[Agente, ...]
    fatores: Fatores
    matriz_sensibilidade: MatrizSensibilidade
    nota_setorial_macro: NotaSetorialMacro

    @model_validator(mode="after")
    def _escala_por_coluna(self) -> Self:
        colunas = set(self.matriz_sensibilidade.colunas)
        fatores = set(self.nota_setorial_macro.fatores)
        if colunas != fatores:
            raise ValueError(
                f"nota_setorial_macro.fatores difere das colunas da matriz: "
                f"faltam {sorted(colunas - fatores)}, sobram {sorted(fatores - colunas)}"
            )
        return self

    @model_validator(mode="after")
    def _agentes_unicos(self) -> Self:
        ids = [a.id for a in self.agentes]
        repetidos = sorted({i for i in ids if ids.count(i) > 1})
        if repetidos:
            raise ValueError(f"agentes com id repetido: {repetidos}")
        return self
