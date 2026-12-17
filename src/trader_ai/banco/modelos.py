"""Tabelas do banco (SQLAlchemy 2, estilo tipado com Mapped).

Dois grupos com regras diferentes de escrita:
- COLETA: dados de fontes externas. Upsert idempotente por chave única (regra 5), então o
  papel da aplicação pode fazer UPDATE nelas.
- HISTÓRICO: execuções, notas, carteiras, alertas, decisões. Só INSERT (regra 3). O papel da
  aplicação não tem permissão de UPDATE nem DELETE: o banco recusa, não só o código.
"""

import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    MetaData,
    Numeric,
    SmallInteger,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

# Nomes previsíveis para constraints: migrações conseguem referenciá-las e o Alembic
# não gera nomes aleatórios diferentes em cada banco.
CONVENCAO_NOMES = {
    "ix": "ix_%(column_0_label)s",
    "uq": "uq_%(table_name)s_%(column_0_N_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}

Json = dict[str, Any]


class Base(DeclarativeBase):
    metadata = MetaData(naming_convention=CONVENCAO_NOMES)
    type_annotation_map = {  # noqa: RUF012 (atributo de classe exigido pelo SQLAlchemy)
        # NUMERIC sem precisão fixa guarda o decimal exato que a fonte publicou.
        Decimal: Numeric(),
        Json: JSONB,
        datetime: DateTime(timezone=True),
        uuid.UUID: UUID(as_uuid=True),
    }


def _agora() -> Mapped[datetime]:
    return mapped_column(server_default=func.now())


def _id() -> Mapped[int]:
    return mapped_column(BigInteger, primary_key=True, autoincrement=True)


def _execucao_fk() -> Mapped[uuid.UUID]:
    return mapped_column(ForeignKey("execucoes.execucao_id"), index=True)


# =====================================================================
# COLETA (upsert idempotente)
# =====================================================================


class Ativo(Base):
    """Universo de ativos (IBOV + SMLL) com setor da matriz, small cap, liquidez e o resultado
    dos filtros. Recalculado por `trader montar-universo`; upsert por ticker.

    Ticker que sai dos índices não é apagado (sem DELETE): cada montagem o regrava como
    excluído "fora de IBOV/SMLL em <data>". Todo consumidor lê por `banco.universo.universo_atual`
    (linhas da `data_referencia` mais recente), nunca a tabela crua.
    shortcut: só a foto mais recente; trocar por tabela com histórico se precisar reconstruir o
    universo de uma data passada.
    """

    __tablename__ = "ativos"
    ticker: Mapped[str] = mapped_column(String(12), primary_key=True)
    data_referencia: Mapped[date] = mapped_column(Date)  # carteira dos índices usada
    cnpj: Mapped[str | None] = mapped_column(String(18))
    nome: Mapped[str | None]
    setor_cvm: Mapped[str | None] = mapped_column(Text)
    setor: Mapped[str | None]  # setor da matriz de sensibilidade; None = sem mapeamento
    motivo_sem_setor: Mapped[str | None] = mapped_column(Text)
    subsetor: Mapped[str | None]
    segmento: Mapped[str | None]
    is_small_cap: Mapped[bool]
    liquidez_media: Mapped[Decimal | None]  # ADTV em R$ na janela do config
    listado_desde: Mapped[date | None] = mapped_column(Date)
    aprovado: Mapped[bool]
    motivo_exclusao: Mapped[str | None] = mapped_column(Text)
    alerta: Mapped[str | None] = mapped_column(Text)
    fonte: Mapped[str] = mapped_column(String(60))
    coletado_em: Mapped[datetime] = _agora()


class CodigoNegociacaoCvm(Base):
    """Ticker -> CNPJ da companhia, pelo FCA da CVM. Liga preços e índices (por ticker) aos
    balanços e ao cadastro (por CNPJ)."""

    __tablename__ = "codigos_negociacao"
    ticker: Mapped[str] = mapped_column(String(12), primary_key=True)
    cnpj: Mapped[str] = mapped_column(String(18), index=True)
    nome: Mapped[str] = mapped_column(Text)
    inicio_listagem: Mapped[date | None] = mapped_column(Date)
    fonte: Mapped[str] = mapped_column(String(60))
    coletado_em: Mapped[datetime] = _agora()


class SerieMacro(Base):
    __tablename__ = "series_macro"
    indicador: Mapped[str] = mapped_column(String(40), primary_key=True)
    data: Mapped[date] = mapped_column(Date, primary_key=True)
    valor: Mapped[Decimal]
    fonte: Mapped[str] = mapped_column(String(60))
    coletado_em: Mapped[datetime] = _agora()


class ExpectativaFocus(Base):
    """Mediana do Boletim Focus: o que o mercado esperava, na pesquisa do dia `data`, para o
    indicador no `ano_referencia`."""

    __tablename__ = "expectativas_focus"
    indicador: Mapped[str] = mapped_column(String(40), primary_key=True)
    data: Mapped[date] = mapped_column(Date, primary_key=True)
    ano_referencia: Mapped[int] = mapped_column(SmallInteger, primary_key=True)
    mediana: Mapped[Decimal]
    respondentes: Mapped[int | None]
    fonte: Mapped[str] = mapped_column(String(60))
    coletado_em: Mapped[datetime] = _agora()


class ComposicaoIndice(Base):
    """Carteira teórica de um índice da B3 (IBOV, SMLL, IDIV) num dia: quem está e com que peso."""

    __tablename__ = "composicao_indices"
    indice: Mapped[str] = mapped_column(String(10), primary_key=True)
    data: Mapped[date] = mapped_column(Date, primary_key=True)
    ticker: Mapped[str] = mapped_column(String(12), primary_key=True)
    participacao: Mapped[Decimal]  # % do índice
    quantidade_teorica: Mapped[int] = mapped_column(BigInteger)
    fonte: Mapped[str] = mapped_column(String(60))
    coletado_em: Mapped[datetime] = _agora()


class EmpresaCvm(Base):
    """Cadastro de companhias abertas da CVM: o setor declarado decide a rubrica (ex.: seguradora
    que publica no plano geral)."""

    __tablename__ = "empresas_cvm"
    cnpj: Mapped[str] = mapped_column(String(18), primary_key=True)
    cd_cvm: Mapped[str] = mapped_column(String(10))
    nome: Mapped[str] = mapped_column(Text)
    setor: Mapped[str] = mapped_column(Text)
    fonte: Mapped[str] = mapped_column(String(60))
    coletado_em: Mapped[datetime] = _agora()


class PrudencialIfData(Base):
    """Métrica prudencial de um conglomerado no fim do trimestre (IF.data do BCB), formato longo.

    `cod_inst` é o código do IF.data (ex.: "C0080099"); a ligação com o CNPJ da CVM fica em
    config/bancos_ifdata.yaml. Bruto de propósito: a inadimplência é guardada como os dois saldos
    (inadimplida e total) e a fração sai no `calculo`.
    """

    __tablename__ = "indicadores_prudenciais"
    cod_inst: Mapped[str] = mapped_column(String(10), primary_key=True)
    data: Mapped[date] = mapped_column(Date, primary_key=True)
    metrica: Mapped[str] = mapped_column(String(40), primary_key=True)
    valor: Mapped[Decimal]
    fonte: Mapped[str] = mapped_column(String(60))
    coletado_em: Mapped[datetime] = _agora()


class Demonstrativo(Base):
    """Linha bruta dos demonstrativos da CVM (DFP/ITR): uma conta de um documento.

    Bruto de propósito: o mapa de contas (receita, EBIT...) fica no `calculo` e pode mudar sem
    baixar tudo de novo. `inicio` = início do período (no balanço, igual a data_referencia);
    no ITR separa o trimestre do acumulado do ano.
    """

    __tablename__ = "demonstrativos"
    cnpj: Mapped[str] = mapped_column(String(18), primary_key=True)
    data_referencia: Mapped[date] = mapped_column(Date, primary_key=True)
    inicio: Mapped[date] = mapped_column(Date, primary_key=True)
    demonstrativo: Mapped[str] = mapped_column(String(8), primary_key=True)
    conta: Mapped[str] = mapped_column(String(30), primary_key=True)
    cd_cvm: Mapped[str] = mapped_column(String(10), index=True)
    consolidado: Mapped[bool]
    descricao: Mapped[str] = mapped_column(Text)
    valor: Mapped[Decimal]
    versao: Mapped[int] = mapped_column(SmallInteger)
    fonte: Mapped[str] = mapped_column(String(60))
    coletado_em: Mapped[datetime] = _agora()


class ComposicaoCapitalCvm(Base):
    """Ações do capital integralizado e em tesouraria (composição do capital do DFP/ITR da CVM),
    por documento. Quantidades como publicadas: sem unidade na fonte (ações ou milhares)."""

    __tablename__ = "composicao_capital"
    cnpj: Mapped[str] = mapped_column(String(18), primary_key=True)
    data_referencia: Mapped[date] = mapped_column(Date, primary_key=True)
    versao: Mapped[int] = mapped_column(SmallInteger)
    ordinarias: Mapped[int] = mapped_column(BigInteger)
    preferenciais: Mapped[int] = mapped_column(BigInteger)
    total: Mapped[int] = mapped_column(BigInteger)
    tesouraria_ordinarias: Mapped[int] = mapped_column(BigInteger)
    tesouraria_preferenciais: Mapped[int] = mapped_column(BigInteger)
    tesouraria_total: Mapped[int] = mapped_column(BigInteger)
    fonte: Mapped[str] = mapped_column(String(60))
    coletado_em: Mapped[datetime] = _agora()


class PrecoDiario(Base):
    __tablename__ = "precos_diarios"
    ticker: Mapped[str] = mapped_column(String(12), primary_key=True)
    data: Mapped[date] = mapped_column(Date, primary_key=True)
    fechamento: Mapped[Decimal]
    fechamento_ajustado: Mapped[Decimal | None]  # calculado a partir dos proventos
    dividendos: Mapped[Decimal] = mapped_column(server_default=text("0"))
    volume_financeiro: Mapped[Decimal | None]  # necessário para o filtro de liquidez (ADTV)
    fonte: Mapped[str] = mapped_column(String(60))
    coletado_em: Mapped[datetime] = _agora()


class BenchmarkDiario(Base):
    __tablename__ = "benchmarks_diarios"
    indice: Mapped[str] = mapped_column(String(12), primary_key=True)
    data: Mapped[date] = mapped_column(Date, primary_key=True)
    valor: Mapped[Decimal]
    fonte: Mapped[str] = mapped_column(String(60))
    coletado_em: Mapped[datetime] = _agora()


class CotaDiaria(Base):
    """Derivada dos preços: pode ser recalculada, por isso aceita upsert."""

    __tablename__ = "cota_diaria"
    carteira_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("carteiras.carteira_id"), primary_key=True
    )
    data: Mapped[date] = mapped_column(Date, primary_key=True)
    valor_cota: Mapped[Decimal]
    retorno_dia: Mapped[Decimal]


# =====================================================================
# HISTÓRICO (append-only)
# =====================================================================


class Execucao(Base):
    __tablename__ = "execucoes"
    execucao_id: Mapped[uuid.UUID] = mapped_column(
        primary_key=True, server_default=func.gen_random_uuid()
    )
    data: Mapped[datetime] = _agora()
    tipo: Mapped[str] = mapped_column(String(20))
    modelo_llm: Mapped[str | None]
    versao_prompts: Mapped[str | None]
    config_json: Mapped[Json]  # cópia integral da config usada (regra 4)
    contexto_macro_json: Mapped[Json | None]

    __table_args__ = (CheckConstraint("tipo IN ('completa', 'parcial', 'diaria')", name="tipo"),)


class MatrizSensibilidade(Base):
    """Cópia versionada da matriz do config, para consulta em SQL."""

    __tablename__ = "matriz_sensibilidade"
    versao_config: Mapped[str] = mapped_column(String(20), primary_key=True)
    setor: Mapped[str] = mapped_column(String(60), primary_key=True)
    fator: Mapped[str] = mapped_column(String(40), primary_key=True)
    sensibilidade: Mapped[int] = mapped_column(SmallInteger)
    descricao: Mapped[str | None]

    __table_args__ = (CheckConstraint("sensibilidade BETWEEN -2 AND 2", name="faixa"),)


class Cenario(Base):
    __tablename__ = "cenarios"
    id: Mapped[int] = _id()
    execucao_id: Mapped[uuid.UUID] = _execucao_fk()
    cenario: Mapped[str] = mapped_column(String(12))
    horizonte_meses: Mapped[int] = mapped_column(SmallInteger)
    variaveis_json: Mapped[Json]
    probabilidade: Mapped[Decimal]
    gatilhos_json: Mapped[Json | None]

    __table_args__ = (
        UniqueConstraint("execucao_id", "cenario", "horizonte_meses"),
        CheckConstraint("cenario IN ('pessimista', 'base', 'otimista')", name="cenario"),
        CheckConstraint("probabilidade BETWEEN 0 AND 1", name="probabilidade"),
    )


class NotaAgente(Base):
    __tablename__ = "notas_agentes"
    id: Mapped[int] = _id()
    execucao_id: Mapped[uuid.UUID] = _execucao_fk()
    ticker: Mapped[str] = mapped_column(ForeignKey("ativos.ticker"))
    agente: Mapped[str] = mapped_column(String(30))
    nota_pess: Mapped[Decimal]
    nota_base: Mapped[Decimal]
    nota_otim: Mapped[Decimal]
    nota_calculada: Mapped[Decimal | None]  # preenchida pelo código, não pela IA
    ajuste_ia: Mapped[int] = mapped_column(SmallInteger)
    confianca: Mapped[Decimal]
    justificativa: Mapped[str] = mapped_column(Text)
    fontes_json: Mapped[Json]
    saida_json: Mapped[Json]  # saída completa do agente, como validada pelo contrato

    __table_args__ = (
        UniqueConstraint("execucao_id", "ticker", "agente"),
        CheckConstraint("ajuste_ia BETWEEN -3 AND 3", name="ajuste"),
        CheckConstraint("confianca BETWEEN 0 AND 1", name="confianca"),
        CheckConstraint(
            "nota_pess BETWEEN 1 AND 10 AND nota_base BETWEEN 1 AND 10 "
            "AND nota_otim BETWEEN 1 AND 10",
            name="notas",
        ),
    )


class Carteira(Base):
    """Sem data_fim: o fim de uma carteira é o data_inicio da seguinte (evita UPDATE)."""

    __tablename__ = "carteiras"
    carteira_id: Mapped[uuid.UUID] = mapped_column(
        primary_key=True, server_default=func.gen_random_uuid()
    )
    execucao_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("execucoes.execucao_id"), index=True
    )
    tipo: Mapped[str] = mapped_column(String(10))
    data_inicio: Mapped[date] = mapped_column(Date)
    criado_em: Mapped[datetime] = _agora()

    __table_args__ = (CheckConstraint("tipo IN ('ia', 'usuario')", name="tipo"),)


class PosicaoCarteira(Base):
    __tablename__ = "posicoes_carteira"
    id: Mapped[int] = _id()
    carteira_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("carteiras.carteira_id"))
    ticker: Mapped[str] = mapped_column(String(12))
    peso_alvo: Mapped[Decimal]
    preco_referencia: Mapped[Decimal | None]
    score_final: Mapped[Decimal | None]

    __table_args__ = (
        UniqueConstraint("carteira_id", "ticker"),
        CheckConstraint("peso_alvo BETWEEN 0 AND 1", name="peso"),
    )


class AlertaValidacao(Base):
    __tablename__ = "alertas_validacao"
    id: Mapped[int] = _id()
    execucao_id: Mapped[uuid.UUID] = _execucao_fk()
    carteira_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("carteiras.carteira_id"))
    ticker: Mapped[str | None] = mapped_column(String(12))
    severidade: Mapped[str] = mapped_column(String(10))
    mensagem: Mapped[str] = mapped_column(Text)
    criado_em: Mapped[datetime] = _agora()

    __table_args__ = (
        CheckConstraint("severidade IN ('info', 'atencao', 'critico')", name="severidade"),
    )


class SugestaoOrdem(Base):
    __tablename__ = "sugestoes_ordem"
    sugestao_id: Mapped[int] = _id()
    execucao_id: Mapped[uuid.UUID] = _execucao_fk()
    ticker: Mapped[str] = mapped_column(String(12))
    acao: Mapped[str] = mapped_column(String(10))
    peso_atual: Mapped[Decimal]
    peso_alvo: Mapped[Decimal]
    motivo: Mapped[str] = mapped_column(Text)
    parecer_validador: Mapped[str | None] = mapped_column(String(10))

    __table_args__ = (
        CheckConstraint(
            "acao IN ('comprar', 'vender', 'aumentar', 'reduzir', 'manter')", name="acao"
        ),
        CheckConstraint("parecer_validador IN ('aprova', 'questiona', 'reprova')", name="parecer"),
    )


class DecisaoUsuario(Base):
    """Decisão sobre uma sugestão. Nova decisão = nova linha; vale a mais recente."""

    __tablename__ = "decisoes_usuario"
    id: Mapped[int] = _id()
    sugestao_id: Mapped[int] = mapped_column(ForeignKey("sugestoes_ordem.sugestao_id"), index=True)
    decisao: Mapped[str] = mapped_column(String(10))
    comentario: Mapped[str | None] = mapped_column(Text)
    decidido_em: Mapped[datetime] = _agora()

    __table_args__ = (
        CheckConstraint("decisao IN ('aceita', 'recusada', 'adiada')", name="decisao"),
    )


class TransacaoUsuario(Base):
    """Sem FK para ativos: você pode ter ativos fora do universo coberto pelo sistema."""

    __tablename__ = "transacoes_usuario"
    id: Mapped[int] = _id()
    data: Mapped[date] = mapped_column(Date)
    ticker: Mapped[str] = mapped_column(String(12))
    qtd: Mapped[Decimal]  # positiva = compra, negativa = venda
    preco: Mapped[Decimal]
    custos: Mapped[Decimal] = mapped_column(server_default=text("0"))
    registrado_em: Mapped[datetime] = _agora()

    __table_args__ = (
        CheckConstraint("qtd <> 0", name="qtd"),
        CheckConstraint("preco > 0", name="preco"),
    )


class Coleta(Base):
    """Registro de cada coleta (F2.0): uma linha por fonte x alvo x execução. Append-only."""

    __tablename__ = "coletas"
    id: Mapped[int] = _id()
    fonte: Mapped[str] = mapped_column(String(60))
    alvo: Mapped[str] = mapped_column(String(60))  # ex.: indicador "selic_meta"
    inicio: Mapped[date | None] = mapped_column(Date)  # período pedido à fonte
    fim: Mapped[date | None] = mapped_column(Date)
    status: Mapped[str] = mapped_column(String(10))
    linhas_recebidas: Mapped[int] = mapped_column(server_default=text("0"))
    linhas_novas: Mapped[int] = mapped_column(server_default=text("0"))
    linhas_alteradas: Mapped[int] = mapped_column(server_default=text("0"))  # revisões da fonte
    duracao_ms: Mapped[int]
    mensagem: Mapped[str | None] = mapped_column(Text)
    iniciado_em: Mapped[datetime]

    __table_args__ = (CheckConstraint("status IN ('sucesso', 'erro')", name="status"),)


TABELAS_COLETA = frozenset(
    {
        "ativos",
        "codigos_negociacao",
        "series_macro",
        "expectativas_focus",
        "empresas_cvm",
        "composicao_indices",
        "demonstrativos",
        "composicao_capital",
        "indicadores_prudenciais",
        "precos_diarios",
        "benchmarks_diarios",
        "cota_diaria",
    }
)
TABELAS_HISTORICO = frozenset(Base.metadata.tables) - TABELAS_COLETA
