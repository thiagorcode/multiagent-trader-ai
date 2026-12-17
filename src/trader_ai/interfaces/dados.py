"""Objetos de valor que cruzam as portas: o vocabulário comum entre núcleo e adaptadores.

São dataclasses imutáveis e sem dependência externa. Valores monetários e taxas usam
Decimal: o número guardado é exatamente o que a fonte publicou (float arredondaria).
"""

from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from enum import StrEnum


class IndicadorMacro(StrEnum):
    """Indicadores macro no vocabulário do domínio. Cada adaptador mapeia para o código da sua
    fonte (ex.: SELIC_META -> série 432 do SGS); o núcleo nunca vê esses códigos."""

    SELIC_META = "selic_meta"  # % a.a., vigente no dia
    CDI_DIARIO = "cdi_diario"  # % ao dia
    IPCA_MENSAL = "ipca_mensal"  # variação % no mês
    USD_BRL = "usd_brl"  # dólar comercial, venda, R$ por US$
    IBC_BR = "ibc_br"  # índice de atividade, dessazonalizado
    CONCESSOES_CREDITO = "concessoes_credito"  # R$ milhões no mês, total
    INADIMPLENCIA = "inadimplencia"  # % da carteira de crédito com atraso > 90 dias
    FED_FUNDS = "fed_funds"  # % a.a. (FRED)
    TREASURY_10A = "treasury_10a"  # % a.a. (FRED)
    NTNB_JURO_REAL_LONGO = "ntnb_juro_real_longo"  # % a.a. real, taxa de compra (Tesouro Direto)


@dataclass(frozen=True, slots=True)
class PontoMacro:
    indicador: IndicadorMacro
    data: date
    valor: Decimal
    fonte: str  # ex.: "bcb_sgs:432" — rastreabilidade de onde veio o número


class IndicadorFocus(StrEnum):
    """Indicadores do Boletim Focus (expectativas do mercado), no vocabulário do domínio."""

    IPCA = "ipca"  # variação % no ano
    SELIC = "selic"  # % a.a. no fim do ano
    CAMBIO = "cambio"  # R$ por US$ no fim do ano
    PIB = "pib"  # crescimento % no ano
    RESULTADO_PRIMARIO = "resultado_primario"  # % do PIB


@dataclass(frozen=True, slots=True)
class ExpectativaAnual:
    """Mediana do que o mercado esperava, na pesquisa do dia `data`, para `ano_referencia`."""

    indicador: IndicadorFocus
    data: date
    ano_referencia: int
    mediana: Decimal
    respondentes: int | None
    fonte: str


class IndiceB3(StrEnum):
    IBOV = "IBOV"
    SMLL = "SMLL"
    IDIV = "IDIV"


@dataclass(frozen=True, slots=True)
class PontoBenchmark:
    """Valor diário de um benchmark. `valor` muda de unidade conforme o benchmark:
    - IBOV, SMLL e IDIV: pontos (fechamento do índice). São índices de retorno total (reinvestem
      proventos; a confirmar na metodologia da B3): comparar com a carteira exige preço ajustado
      por proventos (F2.3), não o fechamento puro;
    - CDI: % ao dia (taxa do dia, como o SGS 12 publica). Tem calendário próprio (há dias de CDI
      sem pregão, ex.: feriados de São Paulo, 24 e 31/12): compor sobre a própria série, sem
      supor o mesmo calendário dos índices."""

    indice: str  # "IBOV", "SMLL", "IDIV" ou "CDI"
    data: date
    valor: Decimal
    fonte: str


@dataclass(frozen=True, slots=True)
class ParticipacaoIndice:
    """Peso de uma ação na carteira teórica do índice no dia `data`."""

    indice: IndiceB3
    data: date
    ticker: str
    participacao: Decimal  # % do índice (0.562 = 0,562%)
    quantidade_teorica: int
    fonte: str


@dataclass(frozen=True, slots=True)
class EmpresaCadastro:
    """Companhia aberta no cadastro da CVM: o setor de atividade declarado (SETOR_ATIV)."""

    cnpj: str
    cd_cvm: str
    nome: str
    setor: str  # ex.: "Bancos", "Seguradoras e Corretoras", "Emp. Adm. Part. - Energia Elétrica"
    fonte: str


@dataclass(frozen=True, slots=True)
class CodigoNegociacao:
    """Código de negociação na B3 (ex.: PETR4) de uma companhia aberta, pelo FCA da CVM.

    Cada classe é um ativo próprio: PETR3 e PETR4 são dois códigos do mesmo CNPJ.
    """

    ticker: str
    cnpj: str
    nome: str
    inicio_listagem: date | None  # Data_Inicio_Listagem da companhia (sobrevive a troca de código)
    fonte: str


@dataclass(frozen=True, slots=True)
class AtivoUniverso:
    """Um ticker do universo (IBOV + SMLL) com setor, small cap, liquidez e o resultado dos
    filtros. Montado pelo `calculo`, gravado na tabela `ativos`."""

    ticker: str
    data_referencia: date  # carteira dos índices usada
    cnpj: str | None
    nome: str | None
    setor_cvm: str | None
    setor: str | None  # setor da matriz de sensibilidade
    motivo_sem_setor: str | None
    is_small_cap: bool
    liquidez_media: Decimal | None  # ADTV, R$
    listado_desde: date | None
    motivo_exclusao: str | None  # None = aprovado nos filtros
    alerta: str | None  # dado suspeito que não exclui (ex.: troca de código na janela)
    fonte: str

    @property
    def aprovado(self) -> bool:
        return self.motivo_exclusao is None


@dataclass(frozen=True, slots=True)
class Cotacao:
    ticker: str
    data: date
    abertura: Decimal
    maxima: Decimal
    minima: Decimal
    fechamento: Decimal
    volume_financeiro: Decimal  # R$ negociados no dia
    fonte: str


class TipoProvento(StrEnum):
    DIVIDENDO = "dividendo"
    JCP = "jcp"  # juros sobre capital próprio
    BONIFICACAO = "bonificacao"
    DESDOBRAMENTO = "desdobramento"
    GRUPAMENTO = "grupamento"


@dataclass(frozen=True, slots=True)
class Provento:
    ticker: str
    tipo: TipoProvento
    data_com: date  # último dia com direito
    data_pagamento: date | None
    valor: Decimal  # R$ por ação (dinheiro) ou fator (eventos de quantidade)
    fonte: str


@dataclass(frozen=True, slots=True)
class LinhaDemonstrativo:
    """Uma conta de um demonstrativo financeiro (formato dos dados abertos da CVM)."""

    cnpj: str
    cd_cvm: str
    data_referencia: date  # fim do período (balanço: a data da posição)
    inicio: date  # início do período; no balanço (BPA/BPP) é igual a data_referencia
    demonstrativo: str  # "BPA", "BPP", "DRE", "DFC_MI", "DFC_MD", "DVA"
    consolidado: bool  # False = individual (empresa sem demonstrativo consolidado)
    conta: str  # código hierárquico, ex.: "3.01"
    descricao: str
    valor: Decimal  # em R$ (já multiplicado pela escala da fonte)
    versao: int  # reapresentação do documento (maior = mais recente)
    fonte: str


@dataclass(frozen=True, slots=True)
class ComposicaoCapital:
    """Quantidade de ações do capital integralizado e em tesouraria, por espécie, na data de
    referência do DFP/ITR (arquivo composicao_capital da CVM), exatamente como publicada.

    Atenção: o arquivo não traz unidade e cada empresa escolhe a sua. DFP 2025: Petrobras e WEG
    em ações, Itaú e Vale em milhares de ações. Não use a quantidade crua como número de ações:
    a escala sai de `calculo.acoes.acoes_em_circulacao` (comparação com a B3), aplicada na leitura.
    A composição é por espécie (ON/PN), nunca por unit: o valor de mercado de quem negocia unit
    (SANB11, TAEE11) é a soma de ações da espécie x preço da espécie (F3.2d).
    """

    cnpj: str
    data_referencia: date
    versao: int
    ordinarias: int
    preferenciais: int
    total: int
    tesouraria_ordinarias: int
    tesouraria_preferenciais: int
    tesouraria_total: int
    fonte: str

    @property
    def em_circulacao(self) -> int | None:
        """Total menos tesouraria; None se o total é 0 ou a tesouraria passa do total."""
        if self.total <= 0 or self.tesouraria_total > self.total:
            return None
        return self.total - self.tesouraria_total


class MetricaPrudencial(StrEnum):
    """Métricas prudenciais de um conglomerado no fim do trimestre (IF.data do Banco Central)."""

    INDICE_BASILEIA = "indice_basileia"  # fração (0.165 = 16,5%): PR / RWA
    INDICE_CAPITAL_PRINCIPAL = "indice_capital_principal"  # fração: capital principal / RWA
    # R$: carteira com atraso > 90 dias, "arrastada" (o saldo todo da operação, não só a parcela).
    # Só existe a partir de 2025-03 (Res. CMN 4.966); antes o IF.data só tinha os níveis AA-H.
    CARTEIRA_INADIMPLIDA = "carteira_inadimplida"
    CARTEIRA_CREDITO = "carteira_credito"  # R$: carteira ativa total (denominador da anterior)


@dataclass(frozen=True, slots=True)
class IndicadorPrudencial:
    cod_inst: str  # código do conglomerado prudencial no IF.data (ex.: "C0080099" = Itaú)
    data: date  # último dia do trimestre
    metrica: MetricaPrudencial
    valor: Decimal
    fonte: str
