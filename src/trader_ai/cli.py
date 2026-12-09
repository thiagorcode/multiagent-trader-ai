"""Linha de comando do projeto: `uv run trader <comando>`.

É a "raiz de composição": o único lugar que conhece todos os módulos e os liga.
"""

import argparse
import sys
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


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="trader", description="Carteira recomendada multiagente")
    sub = parser.add_subparsers(dest="comando", required=True)

    p = sub.add_parser("validar-config", help="valida config_carteira.yaml e rubricas_agentes.yaml")
    p.add_argument("--config", type=Path, default=ARQUIVO_CONFIG)
    p.add_argument("--rubricas", type=Path, default=ARQUIVO_RUBRICAS)
    p.set_defaults(executar=_validar_config)

    args = parser.parse_args(argv)
    codigo: int = args.executar(args)
    return codigo


if __name__ == "__main__":
    sys.exit(main())
