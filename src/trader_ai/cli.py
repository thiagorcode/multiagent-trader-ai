"""Linha de comando do projeto: `uv run trader <comando>`.

É a "raiz de composição": o único lugar que conhece todos os módulos e os liga.
"""

from __future__ import annotations  # anotações viram texto: tipos só do TYPE_CHECKING valem

import argparse
import logging
import sys
from collections.abc import Callable
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import TYPE_CHECKING
from zoneinfo import ZoneInfo

from trader_ai.calculo.reguas import validar_reguas
from trader_ai.config import (
    ErroConfig,
    carregar_bancos_ifdata,
    carregar_cadastro_ativos,
    carregar_config,
    carregar_rubricas,
)
from trader_ai.config.carregar import (
    ARQUIVO_BANCOS,
    ARQUIVO_CADASTRO,
    ARQUIVO_CONFIG,
    ARQUIVO_RUBRICAS,
)
from trader_ai.interfaces import AtivoUniverso, IndiceB3

if TYPE_CHECKING:  # só para o mypy: em tempo de execução estes imports ficam nos comandos
    from sqlalchemy import Engine

    from trader_ai.coletor.execucao import ResultadoColeta
    from trader_ai.coletor.http import ClienteHttp


def _validar_config(args: argparse.Namespace) -> int:
    try:
        config = carregar_config(args.config)
        rubricas = carregar_rubricas(args.rubricas)
        bancos = carregar_bancos_ifdata(args.bancos)
        reguas = validar_reguas(rubricas)
        cadastro = carregar_cadastro_ativos(config, args.cadastro)
    except (ErroConfig, ValueError) as e:
        print(f"ERRO {e}", file=sys.stderr)
        return 1

    c = config.carteira
    print(f"OK {args.config} (versão {config.versao_config})")
    print(f"   ativos: {c.numero_ativos.min}-{c.numero_ativos.max}", end="")
    print(f" · peso por ativo: {c.peso_por_ativo.min:.0%}-{c.peso_por_ativo.max:.0%}", end="")
    print(f" · teto por setor: {c.peso_max_por_setor:.0%}")
    print(f"   pesos padrão: {_fmt_pesos(config.pesos.padrao.model_dump())}")
    print(f"   pesos small cap: {_fmt_pesos(config.pesos.small_cap.model_dump())}")
    m = config.matriz_sensibilidade
    print(f"   matriz: {len(m.setores)} setores x {len(m.colunas)} fatores")
    print(f"OK {args.rubricas} (versão {rubricas.versao_rubricas}, {reguas} réguas com faixas)")
    print(f"OK {args.bancos} ({len(bancos.bancos)} bancos ligados ao IF.data)")
    print(
        f"OK {args.cadastro} ({len(cadastro.setor_cvm)} setores CVM, "
        f"{len(cadastro.setor_por_ticker)} setores e {len(cadastro.cnpj_por_ticker)} CNPJs "
        "por ticker)"
    )
    return 0


def _fmt_pesos(pesos: dict[str, float]) -> str:
    return ", ".join(f"{nome} {peso:.0%}" for nome, peso in pesos.items())


def _coletar_macro(args: argparse.Namespace) -> int:
    # Imports aqui dentro: `validar-config` não precisa de banco nem de HTTP para rodar.
    from trader_ai.coletor.bcb_sgs import FonteBcbSgs
    from trader_ai.coletor.macro import coletar_macro
    from trader_ai.interfaces import IndicadorMacro

    def coletar(http: ClienteHttp, engine: Engine) -> list[ResultadoColeta]:
        fonte = FonteBcbSgs(http)
        indicadores = [IndicadorMacro(i) for i in args.indicador or sorted(fonte.suporta())]
        return coletar_macro(fonte, "bcb_sgs", engine, indicadores, args.desde, date.today())

    return _executar_coleta(args, coletar)


def _coletar_ntnb(args: argparse.Namespace) -> int:
    """Comando próprio (não dentro de coletar-macro): outra fonte, com outro nome em `coletas`,
    e `--indicador` do coletar-macro só conhece as séries do SGS."""
    from trader_ai.coletor.macro import coletar_macro
    from trader_ai.coletor.tesouro_direto import INDICADOR, FonteTesouroDireto

    def coletar(http: ClienteHttp, engine: Engine) -> list[ResultadoColeta]:
        fonte = FonteTesouroDireto(http)
        return coletar_macro(fonte, "tesouro_direto", engine, [INDICADOR], args.desde, date.today())

    return _executar_coleta(args, coletar)


def _coletar_focus(args: argparse.Namespace) -> int:
    from trader_ai.coletor.bcb_focus import INDICADORES, FonteBcbFocus
    from trader_ai.coletor.focus import coletar_focus
    from trader_ai.interfaces import IndicadorFocus

    def coletar(http: ClienteHttp, engine: Engine) -> list[ResultadoColeta]:
        indicadores = [IndicadorFocus(i) for i in args.indicador or INDICADORES]
        fonte = FonteBcbFocus(http)
        return coletar_focus(fonte, "bcb_focus", engine, indicadores, args.desde, date.today())

    return _executar_coleta(args, coletar)


def _coletar_precos(args: argparse.Namespace) -> int:
    from trader_ai.coletor.b3_cotahist import FonteB3Cotahist
    from trader_ai.coletor.precos import coletar_precos

    def coletar(http: ClienteHttp, engine: Engine) -> list[ResultadoColeta]:
        hoje = date.today()
        desde = args.desde or date(hoje.year - 5, 1, 1)
        return coletar_precos(FonteB3Cotahist(http), "b3_cotahist", engine, desde, hoje)

    return _executar_coleta(args, coletar)


def _coletar_indices(args: argparse.Namespace) -> int:
    from trader_ai.coletor.b3_indices import FonteB3Indices
    from trader_ai.coletor.indices import coletar_indices

    def coletar(http: ClienteHttp, engine: Engine) -> list[ResultadoColeta]:
        indices = [IndiceB3(i) for i in args.indice or IndiceB3]
        fonte = FonteB3Indices(http)
        return coletar_indices(fonte, "b3_indices", engine, indices, date.today())

    return _executar_coleta(args, coletar)


def _coletar_balancos(args: argparse.Namespace) -> int:
    from trader_ai.coletor.balancos import coletar_balancos
    from trader_ai.coletor.cvm_balancos import FonteCvmBalancos

    def coletar(http: ClienteHttp, engine: Engine) -> list[ResultadoColeta]:
        return coletar_balancos(FonteCvmBalancos(http), "cvm", engine, date.today())

    return _executar_coleta(args, coletar)


def _coletar_cadastro(args: argparse.Namespace) -> int:
    from trader_ai.coletor.cadastro import coletar_cadastro
    from trader_ai.coletor.cvm_cadastro import FonteCvmCadastro

    def coletar(http: ClienteHttp, engine: Engine) -> list[ResultadoColeta]:
        return [coletar_cadastro(FonteCvmCadastro(http), "cvm", engine, date.today())]

    return _executar_coleta(args, coletar)


# Etapas do job diário ainda sem fonte: aparecem no resumo, sem falhar o job.
PENDENTES_DIARIO = {
    "proventos": "fonte não implementada (F2.3)",
    "aluguel": "fonte oficial da B3 não encontrada (F2.5)",
}


def _atualizar_diario(args: argparse.Namespace) -> int:
    """Job diário: preços, composição dos índices, séries do SGS, NTN-B, benchmarks e a
    conferência de calendário (todo pregão do IBOV tem preço), nessa ordem.
    Cada alvo tem sua transação: um que falha não impede os outros (exit 1 no fim)."""
    from trader_ai.coletor.b3_benchmarks import FonteB3Benchmarks
    from trader_ai.coletor.b3_cotahist import FonteB3Cotahist
    from trader_ai.coletor.b3_indices import FonteB3Indices
    from trader_ai.coletor.bcb_sgs import FonteBcbSgs
    from trader_ai.coletor.benchmarks import coletar_benchmarks, conferir_calendario
    from trader_ai.coletor.indices import coletar_indices
    from trader_ai.coletor.macro import coletar_macro
    from trader_ai.coletor.precos import coletar_precos
    from trader_ai.coletor.tesouro_direto import INDICADOR as NTNB
    from trader_ai.coletor.tesouro_direto import FonteTesouroDireto

    def coletar(http: ClienteHttp, engine: Engine) -> list[ResultadoColeta]:
        # "Hoje" da B3, não do servidor: rodando em UTC (ex.: GitHub Actions) depois das 21h,
        # date.today() já seria amanhã e o dia corrente entraria como "ontem" nos benchmarks.
        hoje = datetime.now(ZoneInfo("America/Sao_Paulo")).date()
        cinco_anos = date(hoje.year - 5, 1, 1)
        sgs = FonteBcbSgs(http)
        return [
            *coletar_precos(FonteB3Cotahist(http), "b3_cotahist", engine, cinco_anos, hoje),
            *coletar_indices(FonteB3Indices(http), "b3_indices", engine, list(IndiceB3), hoje),
            *coletar_macro(sgs, "bcb_sgs", engine, sorted(sgs.suporta()), date(2010, 1, 1), hoje),
            *coletar_macro(
                FonteTesouroDireto(http), "tesouro_direto", engine, [NTNB], date(2010, 1, 1), hoje
            ),
            *coletar_benchmarks(
                FonteB3Benchmarks(http), "b3_indices_historico", sgs, "bcb_sgs", engine,
                list(IndiceB3), cinco_anos, hoje,
            ),
            # por último: confere o que as etapas acima deixaram no banco
            conferir_calendario(engine, cinco_anos, hoje - timedelta(days=1)),
        ]  # fmt: skip

    codigo = _executar_coleta(args, coletar)
    for etapa, motivo in PENDENTES_DIARIO.items():
        print(f"pendente: {etapa} ({motivo})")
    return codigo


def _coletar_codigos(args: argparse.Namespace) -> int:
    from trader_ai.coletor.codigos import coletar_codigos
    from trader_ai.coletor.cvm_fca import FonteCvmFca

    def coletar(http: ClienteHttp, engine: Engine) -> list[ResultadoColeta]:
        hoje = date.today()
        return [coletar_codigos(FonteCvmFca(http, hoje), "cvm", engine, hoje)]

    return _executar_coleta(args, coletar)


def _montar_universo(args: argparse.Namespace) -> int:
    """Universo IBOV + SMLL -> tabela `ativos`. Registrado em `coletas` (alvo "universo")."""
    from trader_ai.banco import universo as leitura
    from trader_ai.banco.conexao import ErroConexao, criar_engine
    from trader_ai.banco.series import gravar_ativos
    from trader_ai.calculo.universo import DadosTicker, data_da_composicao, montar_universo
    from trader_ai.coletor.execucao import executar_coleta
    from trader_ai.interfaces import ErroFonte

    try:
        config = carregar_config(args.config)
        cadastro = carregar_cadastro_ativos(config, args.cadastro)
        engine = criar_engine()
    except (ErroConfig, ErroConexao) as e:
        print(f"ERRO {e}", file=sys.stderr)
        return 1

    u = config.universo
    janela: list[date] = []

    def montar() -> list[AtivoUniverso]:
        with engine.connect() as c:
            datas, composicao = leitura.composicao_recente(c, u.base)
            try:
                data_ref = data_da_composicao(datas, u.base)
            except ValueError as e:
                raise ErroFonte(str(e)) from e
            # quem saiu dos índices é regravado como excluído (montar_universo: indices vazio)
            tickers = sorted(composicao.keys() | leitura.tickers_gravados(c))
            codigos = leitura.codigos(c, tickers)
            empresas = leitura.empresas(c)
            primeira = leitura.primeira_negociacao(c, tickers)
            pregoes, volumes = leitura.volumes_ultimos_pregoes(c, tickers, u.liquidez.janela_dias)
        if not pregoes:
            raise ErroFonte("sem preços no banco: rode coletar-precos")
        janela.extend(pregoes)
        return montar_universo(
            [
                DadosTicker(t, composicao.get(t, frozenset()), primeira.get(t), volumes.get(t, []))
                for t in tickers
            ],
            codigos=codigos,
            empresas=empresas,
            pregoes_janela=len(pregoes),
            inicio_janela=pregoes[-1],
            data_base=pregoes[0],
            data_referencia=data_ref,
            universo=u,
            cadastro=cadastro,
            listagem=args.listagem,
            fonte=f"universo:listagem_{args.listagem}",
        )

    ativos: list[AtivoUniverso] = []

    def buscar() -> list[AtivoUniverso]:
        ativos.extend(montar())
        return ativos

    hoje = date.today()
    try:
        r = executar_coleta(
            engine,
            fonte="calculo",
            alvo="universo",
            inicio=hoje,
            fim=hoje,
            buscar=buscar,
            gravar=gravar_ativos,
        )
    finally:
        engine.dispose()
    if r.erro:
        print(f"ERRO {r.erro}", file=sys.stderr)
        return 1
    _imprimir_universo(ativos, r)
    print(f"janela de liquidez: {len(janela)} pregões ({janela[-1]} a {janela[0]})")
    if len(janela) < u.liquidez.janela_dias:
        print(
            f"ALERTA: a janela pede {u.liquidez.janela_dias} pregões e o banco só tem "
            f"{len(janela)}: ADTV calculado com menos dias (rode coletar-precos)"
        )
    return 0


def _imprimir_universo(ativos: list[AtivoUniverso], r: ResultadoColeta) -> None:
    from collections import Counter

    fora = [a for a in ativos if (a.motivo_exclusao or "").startswith("fora de ")]
    membros = [a for a in ativos if a not in fora]
    aprovados = [a for a in membros if a.aprovado]
    print(f"universo: {len(membros)} ativos (carteira de {ativos[0].data_referencia})", end="")
    print(f" · small caps: {sum(a.is_small_cap for a in membros)}")
    print(f"aprovados: {len(aprovados)} · excluídos: {len(membros) - len(aprovados)}")
    motivos = Counter(
        m.split(":")[0].split(" nos ")[0]
        for a in membros
        for m in (a.motivo_exclusao or "").split("; ")
        if m
    )
    for motivo, n in motivos.most_common():
        print(f"   {motivo}: {n}")
    if fora:
        print(
            f"saíram dos índices (regravados como excluídos): {', '.join(a.ticker for a in fora)}"
        )
    for a in ativos:
        if a.alerta:
            print(f"ALERTA {a.ticker}: {a.alerta}")
    sem_setor = [a for a in membros if a.setor is None]
    print(f"sem setor da matriz: {len(sem_setor)}")
    for a in sem_setor:
        print(f"   {a.ticker:<7} {a.motivo_sem_setor}")
    print()
    print(f"{'ticker':<7} {'setor':<22} {'small':<5} {'ADTV R$ mi':>10} {'desde':<10} situação")
    for a in ativos:
        adtv = (
            f"{a.liquidez_media / 1_000_000:>10.1f}" if a.liquidez_media is not None else "-" * 10
        )
        situacao = "aprovado" if a.aprovado else f"excluído ({a.motivo_exclusao})"
        print(
            f"{a.ticker:<7} {a.setor or '-':<22} {'sim' if a.is_small_cap else '':<5} {adtv} "
            f"{a.listado_desde or '-'!s:<10} {situacao}"
        )
    if r.resultado:
        x = r.resultado
        print(f"\ngravados em ativos: {x.novas} novos, {x.alteradas} alterados, {x.iguais} iguais")


def _inteiro_positivo(texto: str) -> int:
    n = int(texto)
    if n < 1:
        raise argparse.ArgumentTypeError("precisa ser >= 1")
    return n


def _executar_coleta(
    args: argparse.Namespace,
    coletar: Callable[[ClienteHttp, Engine], list[ResultadoColeta]],
) -> int:
    """Abre banco e HTTP, roda a coleta, fecha tudo e imprime o resumo. Exit 1 se algo falhou."""
    from trader_ai.banco.conexao import ErroConexao, criar_engine
    from trader_ai.coletor.http import ClienteHttp

    try:
        engine = criar_engine()
    except ErroConexao as e:
        print(f"ERRO {e}", file=sys.stderr)
        return 1
    http = ClienteHttp(timeout_s=args.timeout)
    try:
        resultados = coletar(http, engine)
    finally:
        http.fechar()
        engine.dispose()

    print(f"{'alvo':<20} {'período':<23} {'receb.':>7} {'novas':>6} {'alter.':>6} {'ms':>6}")
    for r in resultados:
        periodo = f"{r.inicio} a {r.fim}"
        if r.resultado:
            x = r.resultado
            linha = f"{x.recebidas:>7} {x.novas:>6} {x.alteradas:>6} {r.duracao_ms:>6}"
        else:
            linha = f"ERRO {r.erro}"
        print(f"{r.alvo:<20} {periodo:<23} {linha}")
    erros = sum(1 for r in resultados if r.erro)
    print(f"\n{len(resultados) - erros} ok, {erros} com erro (detalhes na tabela coletas)")
    return 1 if erros else 0


def _coletar_prudencial(args: argparse.Namespace) -> int:
    from trader_ai.coletor.bcb_ifdata import FonteBcbIfData
    from trader_ai.coletor.prudencial import coletar_prudencial

    def coletar(http: ClienteHttp, engine: Engine) -> list[ResultadoColeta]:
        fonte = FonteBcbIfData(http)
        return coletar_prudencial(fonte, "bcb_ifdata", engine, args.trimestres, date.today())

    return _executar_coleta(args, coletar)


def main(argv: list[str] | None = None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    parser = argparse.ArgumentParser(prog="trader", description="Carteira recomendada multiagente")
    sub = parser.add_subparsers(dest="comando", required=True)

    p = sub.add_parser("validar-config", help="valida os YAMLs de config/")
    p.add_argument("--config", type=Path, default=ARQUIVO_CONFIG)
    p.add_argument("--rubricas", type=Path, default=ARQUIVO_RUBRICAS)
    p.add_argument("--bancos", type=Path, default=ARQUIVO_BANCOS)
    p.add_argument("--cadastro", type=Path, default=ARQUIVO_CADASTRO)
    p.set_defaults(executar=_validar_config)

    p = sub.add_parser("coletar-macro", help="coleta séries do Banco Central (SGS) para o banco")
    p.add_argument("--desde", type=date.fromisoformat, default=date(2010, 1, 1))
    p.add_argument("--indicador", action="append", help="repita para vários; padrão: todos")
    p.add_argument("--timeout", type=float, default=30.0, help="segundos por chamada HTTP")
    p.set_defaults(executar=_coletar_macro)

    p = sub.add_parser(
        "coletar-ntnb", help="juro real da NTN-B mais longa (Tesouro Direto) p/ o banco"
    )
    p.add_argument("--desde", type=date.fromisoformat, default=date(2010, 1, 1))
    p.add_argument("--timeout", type=float, default=60.0, help="segundos por chamada HTTP")
    p.set_defaults(executar=_coletar_ntnb)

    p = sub.add_parser("coletar-focus", help="coleta expectativas do Boletim Focus para o banco")
    p.add_argument("--desde", type=date.fromisoformat, default=date(2010, 1, 1))
    p.add_argument("--indicador", action="append", help="repita para vários; padrão: todos")
    p.add_argument("--timeout", type=float, default=30.0, help="segundos por chamada HTTP")
    p.set_defaults(executar=_coletar_focus)

    p = sub.add_parser(
        "coletar-precos", help="cotações diárias da B3 (arquivo COTAHIST) p/ o banco"
    )
    p.add_argument("--desde", type=date.fromisoformat, help="padrão: 1º de janeiro de 5 anos atrás")
    p.add_argument("--timeout", type=float, default=120.0, help="segundos por chamada HTTP")
    p.set_defaults(executar=_coletar_precos)

    p = sub.add_parser("coletar-indices", help="carteira do dia de IBOV, SMLL e IDIV p/ o banco")
    p.add_argument(
        "--indice",
        action="append",
        choices=[i.value for i in IndiceB3],
        help="repita para vários; padrão: todos",
    )
    p.add_argument("--timeout", type=float, default=30.0, help="segundos por chamada HTTP")
    p.set_defaults(executar=_coletar_indices)

    p = sub.add_parser("coletar-balancos", help="DFP (6 anos) e ITR (2 anos) da CVM p/ o banco")
    p.add_argument("--timeout", type=float, default=120.0, help="segundos por chamada HTTP")
    p.set_defaults(executar=_coletar_balancos)

    p = sub.add_parser("coletar-cadastro", help="cadastro da CVM (setor de cada empresa)")
    p.add_argument("--timeout", type=float, default=60.0, help="segundos por chamada HTTP")
    p.set_defaults(executar=_coletar_cadastro)

    p = sub.add_parser("coletar-codigos", help="tickers -> CNPJ pelo FCA da CVM")
    p.add_argument("--timeout", type=float, default=60.0, help="segundos por chamada HTTP")
    p.set_defaults(executar=_coletar_codigos)

    p = sub.add_parser(
        "montar-universo", help="universo IBOV+SMLL com setor, liquidez e filtros -> ativos"
    )
    p.add_argument("--config", type=Path, default=ARQUIVO_CONFIG)
    p.add_argument("--cadastro", type=Path, default=ARQUIVO_CADASTRO)
    p.add_argument(
        "--listagem",
        choices=["precos", "fca"],
        default="fca",
        help="início da listagem: Data_Inicio_Listagem do FCA (com fallback para o 1º pregão) "
        "ou só o 1º pregão em precos_diarios",
    )
    p.set_defaults(executar=_montar_universo)

    p = sub.add_parser(
        "coletar-prudencial", help="Basileia e inadimplência dos bancos (IF.data/BCB) p/ o banco"
    )
    p.add_argument("--trimestres", type=_inteiro_positivo, default=8)
    p.add_argument("--timeout", type=float, default=120.0, help="segundos por chamada HTTP")
    p.set_defaults(executar=_coletar_prudencial)

    p = sub.add_parser(
        "atualizar-diario",
        help="job diário: preços, índices, SGS, NTN-B e benchmarks (IBOV, SMLL, IDIV, CDI)",
    )
    p.add_argument("--timeout", type=float, default=120.0, help="segundos por chamada HTTP")
    p.set_defaults(executar=_atualizar_diario)

    args = parser.parse_args(argv)
    codigo: int = args.executar(args)
    return codigo


if __name__ == "__main__":
    sys.exit(main())
