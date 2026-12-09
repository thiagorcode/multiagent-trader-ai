"""Linha de comando do projeto: `uv run trader <comando>`.

É a "raiz de composição": o único lugar que conhece todos os módulos e os liga.
"""

import argparse
import logging
import sys
from datetime import date
from pathlib import Path

from trader_ai.config import ErroConfig, carregar_config, carregar_rubricas
from trader_ai.config.carregar import ARQUIVO_CONFIG, ARQUIVO_RUBRICAS


def _validar_config(args: argparse.Namespace) -> int:
    try:
        config = carregar_config(args.config)
        rubricas = carregar_rubricas(args.rubricas)
    except ErroConfig as e:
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
    print(f"OK {args.rubricas} (versão {rubricas.versao_rubricas})")
    return 0


def _fmt_pesos(pesos: dict[str, float]) -> str:
    return ", ".join(f"{nome} {peso:.0%}" for nome, peso in pesos.items())


def _coletar_macro(args: argparse.Namespace) -> int:
    # Imports aqui dentro: `validar-config` não precisa de banco nem de HTTP para rodar.
    from trader_ai.banco.conexao import ErroConexao, criar_engine
    from trader_ai.coletor.bcb_sgs import FonteBcbSgs
    from trader_ai.coletor.http import ClienteHttp
    from trader_ai.coletor.macro import coletar_macro
    from trader_ai.interfaces import IndicadorMacro

    try:
        engine = criar_engine()
    except ErroConexao as e:
        print(f"ERRO {e}", file=sys.stderr)
        return 1
    http = ClienteHttp(timeout_s=args.timeout)
    fonte = FonteBcbSgs(http)
    indicadores = [IndicadorMacro(i) for i in args.indicador] if args.indicador else None
    try:
        resultados = coletar_macro(
            fonte,
            "bcb_sgs",
            engine,
            indicadores or sorted(fonte.suporta()),
            desde=args.desde,
            hoje=date.today(),
        )
    finally:
        http.fechar()
        engine.dispose()

    print(f"{'indicador':<20} {'período':<23} {'receb.':>7} {'novas':>6} {'alter.':>6} {'ms':>6}")
    for r in resultados:
        periodo = f"{r.inicio} a {r.fim}"
        if r.resultado:
            x = r.resultado
            linha = f"{x.recebidas:>7} {x.novas:>6} {x.alteradas:>6} {r.duracao_ms:>6}"
        else:
            linha = f"ERRO {r.erro}"
        print(f"{r.indicador.value:<20} {periodo:<23} {linha}")
    erros = sum(1 for r in resultados if r.erro)
    print(f"\n{len(resultados) - erros} ok, {erros} com erro (detalhes na tabela coletas)")
    return 1 if erros else 0


def main(argv: list[str] | None = None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    parser = argparse.ArgumentParser(prog="trader", description="Carteira recomendada multiagente")
    sub = parser.add_subparsers(dest="comando", required=True)

    p = sub.add_parser("validar-config", help="valida config_carteira.yaml e rubricas_agentes.yaml")
    p.add_argument("--config", type=Path, default=ARQUIVO_CONFIG)
    p.add_argument("--rubricas", type=Path, default=ARQUIVO_RUBRICAS)
    p.set_defaults(executar=_validar_config)

    p = sub.add_parser("coletar-macro", help="coleta séries do Banco Central (SGS) para o banco")
    p.add_argument("--desde", type=date.fromisoformat, default=date(2010, 1, 1))
    p.add_argument("--indicador", action="append", help="repita para vários; padrão: todos")
    p.add_argument("--timeout", type=float, default=30.0, help="segundos por chamada HTTP")
    p.set_defaults(executar=_coletar_macro)

    args = parser.parse_args(argv)
    codigo: int = args.executar(args)
    return codigo


if __name__ == "__main__":
    sys.exit(main())
