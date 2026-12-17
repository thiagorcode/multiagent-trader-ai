"""Persistência do que é coletado ou recalculado por upsert (séries, cadastro, universo) e do
registro de coletas."""

from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from datetime import date, datetime
from typing import Any

from sqlalchemy import Boolean, Connection, Table, func, literal_column, or_, select
from sqlalchemy.dialects.postgresql import insert

from trader_ai.banco.modelos import (
    Ativo,
    BenchmarkDiario,
    CodigoNegociacaoCvm,
    Coleta,
    ComposicaoCapitalCvm,
    ComposicaoIndice,
    Demonstrativo,
    EmpresaCvm,
    ExpectativaFocus,
    PrecoDiario,
    PrudencialIfData,
    SerieMacro,
)
from trader_ai.interfaces import (
    AtivoUniverso,
    CodigoNegociacao,
    ComposicaoCapital,
    Cotacao,
    EmpresaCadastro,
    ExpectativaAnual,
    IndicadorPrudencial,
    LinhaDemonstrativo,
    ParticipacaoIndice,
    PontoBenchmark,
    PontoMacro,
)

LOTE = 5000  # linhas por INSERT (menos em tabela larga: ver _upsert)
MAX_PARAMETROS = 65535  # limite do Postgres por comando


@dataclass(frozen=True)
class ResultadoUpsert:
    recebidas: int
    novas: int
    alteradas: int

    @property
    def iguais(self) -> int:
        return self.recebidas - self.novas - self.alteradas


def ultima_data(
    conexao: Connection, modelo: type[SerieMacro | ExpectativaFocus], indicador: str
) -> date | None:
    consulta = select(func.max(modelo.data)).where(modelo.indicador == indicador)
    return conexao.execute(consulta).scalar_one()


def ultima_data_benchmark(conexao: Connection, indice: str) -> date | None:
    consulta = select(func.max(BenchmarkDiario.data)).where(BenchmarkDiario.indice == indice)
    return conexao.execute(consulta).scalar_one()


def datas_sem_preco(conexao: Connection, indice: str, desde: date, ate: date) -> list[date]:
    """Dias com valor do `indice` em benchmarks_diarios e nenhuma linha em precos_diarios."""
    com_indice = select(BenchmarkDiario.data).where(
        BenchmarkDiario.indice == indice, BenchmarkDiario.data.between(desde, ate)
    )
    com_preco = select(PrecoDiario.data).where(PrecoDiario.data.between(desde, ate))
    return sorted(conexao.execute(com_indice.except_(com_preco)).scalars())


def ultima_data_precos(conexao: Connection, ano: int) -> date | None:
    consulta = select(func.max(PrecoDiario.data)).where(
        PrecoDiario.data.between(date(ano, 1, 1), date(ano, 12, 31))
    )
    return conexao.execute(consulta).scalar_one()


def coletado(
    conexao: Connection,
    alvo: str,
    *,
    desde: date | None = None,
    ate: date | None = None,
    iniciada_desde: datetime | None = None,
) -> bool:
    """Houve coleta com sucesso de `alvo` começando em `desde` ou antes / terminando em `ate`
    ou depois / iniciada em `iniciada_desde` ou depois? (consulta o registro de coletas)"""
    consulta = select(Coleta.id).where(Coleta.alvo == alvo, Coleta.status == "sucesso")
    if iniciada_desde is not None:
        consulta = consulta.where(Coleta.iniciado_em >= iniciada_desde)
    if desde is not None:
        consulta = consulta.where(Coleta.inicio <= desde)
    if ate is not None:
        consulta = consulta.where(Coleta.fim >= ate)
    return conexao.execute(consulta.limit(1)).first() is not None


def gravar_pontos(conexao: Connection, pontos: Sequence[PontoMacro]) -> ResultadoUpsert:
    linhas = [
        {"indicador": p.indicador.value, "data": p.data, "valor": p.valor, "fonte": p.fonte}
        for p in pontos
    ]
    return _upsert(conexao, SerieMacro.__table__, linhas, valores=["valor"])


def gravar_benchmarks(conexao: Connection, pontos: Sequence[PontoBenchmark]) -> ResultadoUpsert:
    linhas = [
        {"indice": p.indice, "data": p.data, "valor": p.valor, "fonte": p.fonte} for p in pontos
    ]
    return _upsert(conexao, BenchmarkDiario.__table__, linhas, valores=["valor"])


def gravar_expectativas(
    conexao: Connection, expectativas: Sequence[ExpectativaAnual]
) -> ResultadoUpsert:
    linhas = [
        {
            "indicador": e.indicador.value,
            "data": e.data,
            "ano_referencia": e.ano_referencia,
            "mediana": e.mediana,
            "respondentes": e.respondentes,
            "fonte": e.fonte,
        }
        for e in expectativas
    ]
    return _upsert(conexao, ExpectativaFocus.__table__, linhas, valores=["mediana", "respondentes"])


def gravar_cotacoes(conexao: Connection, cotacoes: Sequence[Cotacao]) -> ResultadoUpsert:
    linhas = [
        {
            "ticker": c.ticker,
            "data": c.data,
            "fechamento": c.fechamento,
            "volume_financeiro": c.volume_financeiro,
            "fonte": c.fonte,
        }
        for c in cotacoes
    ]
    return _upsert(
        conexao, PrecoDiario.__table__, linhas, valores=["fechamento", "volume_financeiro"]
    )


def gravar_composicao(
    conexao: Connection, participacoes: Sequence[ParticipacaoIndice]
) -> ResultadoUpsert:
    linhas = [
        {
            "indice": p.indice.value,
            "data": p.data,
            "ticker": p.ticker,
            "participacao": p.participacao,
            "quantidade_teorica": p.quantidade_teorica,
            "fonte": p.fonte,
        }
        for p in participacoes
    ]
    return _upsert(
        conexao,
        ComposicaoIndice.__table__,
        linhas,
        valores=["participacao", "quantidade_teorica"],
    )


def gravar_demonstrativos(
    conexao: Connection, linhas: Sequence[LinhaDemonstrativo]
) -> ResultadoUpsert:
    return _upsert(
        conexao,
        Demonstrativo.__table__,
        [
            {
                "cnpj": x.cnpj,
                "data_referencia": x.data_referencia,
                "inicio": x.inicio,
                "demonstrativo": x.demonstrativo,
                "conta": x.conta,
                "cd_cvm": x.cd_cvm,
                "consolidado": x.consolidado,
                "descricao": x.descricao,
                "valor": x.valor,
                "versao": x.versao,
                "fonte": x.fonte,
            }
            for x in linhas
        ],
        valores=["cd_cvm", "consolidado", "descricao", "valor", "versao"],
    )


def gravar_composicao_capital(
    conexao: Connection, itens: Sequence[ComposicaoCapital]
) -> ResultadoUpsert:
    valores = [
        "versao",
        "ordinarias",
        "preferenciais",
        "total",
        "tesouraria_ordinarias",
        "tesouraria_preferenciais",
        "tesouraria_total",
    ]
    linhas = [
        {
            "cnpj": x.cnpj,
            "data_referencia": x.data_referencia,
            "fonte": x.fonte,
            **{v: getattr(x, v) for v in valores},
        }
        for x in itens
    ]
    return _upsert(conexao, ComposicaoCapitalCvm.__table__, linhas, valores=valores)


def _upsert(
    conexao: Connection, tabela: Any, linhas: Sequence[dict[str, Any]], valores: list[str]
) -> ResultadoUpsert:
    """Upsert idempotente pela chave primária da tabela.

    - linha nova -> INSERT
    - algum valor mudou (revisão da fonte) -> UPDATE
    - tudo igual -> nada (o WHERE do DO UPDATE impede a escrita)
    `xmax = 0` no RETURNING identifica linhas recém-inseridas (truque padrão do Postgres).
    """
    assert isinstance(tabela, Table)
    tamanho = min(LOTE, MAX_PARAMETROS // len(tabela.columns))  # linhas x colunas < limite
    novas = alteradas = 0
    for lote in _lotes(linhas, tamanho):
        stmt = insert(tabela).values(list(lote))
        upsert = stmt.on_conflict_do_update(
            index_elements=list(tabela.primary_key.columns),
            set_={
                **{v: stmt.excluded[v] for v in valores},
                "fonte": stmt.excluded.fonte,
                "coletado_em": func.now(),
            },
            where=or_(*(tabela.c[v].is_distinct_from(stmt.excluded[v]) for v in valores)),
        ).returning(literal_column("xmax = 0", Boolean).label("inserida"))
        for (inserida,) in conexao.execute(upsert):
            if inserida:
                novas += 1
            else:
                alteradas += 1
    return ResultadoUpsert(recebidas=len(linhas), novas=novas, alteradas=alteradas)


def registrar_coleta(
    conexao: Connection,
    *,
    fonte: str,
    alvo: str,
    inicio: date | None,
    fim: date | None,
    iniciado_em: datetime,
    duracao_ms: int,
    resultado: ResultadoUpsert | None = None,
    erro: str | None = None,
) -> None:
    conexao.execute(
        insert(Coleta).values(
            fonte=fonte,
            alvo=alvo,
            inicio=inicio,
            fim=fim,
            status="erro" if erro else "sucesso",
            linhas_recebidas=resultado.recebidas if resultado else 0,
            linhas_novas=resultado.novas if resultado else 0,
            linhas_alteradas=resultado.alteradas if resultado else 0,
            duracao_ms=duracao_ms,
            mensagem=erro,
            iniciado_em=iniciado_em,
        )
    )


def _lotes(linhas: Sequence[dict[str, Any]], tamanho: int) -> Iterator[Sequence[dict[str, Any]]]:
    for i in range(0, len(linhas), tamanho):
        yield linhas[i : i + tamanho]


def gravar_empresas(conexao: Connection, empresas: Sequence[EmpresaCadastro]) -> ResultadoUpsert:
    linhas = [
        {"cnpj": e.cnpj, "cd_cvm": e.cd_cvm, "nome": e.nome, "setor": e.setor, "fonte": e.fonte}
        for e in empresas
    ]
    return _upsert(conexao, EmpresaCvm.__table__, linhas, valores=["cd_cvm", "nome", "setor"])


def gravar_prudenciais(
    conexao: Connection, indicadores: Sequence[IndicadorPrudencial]
) -> ResultadoUpsert:
    linhas = [
        {
            "cod_inst": x.cod_inst,
            "data": x.data,
            "metrica": x.metrica.value,
            "valor": x.valor,
            "fonte": x.fonte,
        }
        for x in indicadores
    ]
    return _upsert(conexao, PrudencialIfData.__table__, linhas, valores=["valor"])


def gravar_codigos(conexao: Connection, codigos: Sequence[CodigoNegociacao]) -> ResultadoUpsert:
    linhas = [
        {
            "ticker": c.ticker,
            "cnpj": c.cnpj,
            "nome": c.nome,
            "inicio_listagem": c.inicio_listagem,
            "fonte": c.fonte,
        }
        for c in codigos
    ]
    return _upsert(
        conexao,
        CodigoNegociacaoCvm.__table__,
        linhas,
        valores=["cnpj", "nome", "inicio_listagem"],
    )


def gravar_ativos(conexao: Connection, ativos: Sequence[AtivoUniverso]) -> ResultadoUpsert:
    valores = [
        "data_referencia",
        "cnpj",
        "nome",
        "setor_cvm",
        "setor",
        "motivo_sem_setor",
        "is_small_cap",
        "liquidez_media",
        "listado_desde",
        "aprovado",
        "motivo_exclusao",
        "alerta",
    ]
    linhas = [
        {"ticker": a.ticker, "fonte": a.fonte, **{v: getattr(a, v) for v in valores}}
        for a in ativos
    ]
    return _upsert(conexao, Ativo.__table__, linhas, valores=valores)
