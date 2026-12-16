"""Réguas: das chaves de faixa do YAML (">=20%", "15-20%", "caixa líquido") para intervalos.

Formas aceitas (qualquer outra é ValueError):
- comparador: ">=x", ">x", "<=x", "<x" (ex.: "< -25%");
- intervalo: "a-b" ou "a a b" (ex.: "1.0-2.0", "-10 a 10%");
- nomeado: "caixa líquido" e "negativo" = valor < 0. Tem precedência: um "<=x" aberto para baixo
  na mesma régua começa em 0 (endividamento: "caixa líquido" < 0, "<=1.0" = 0 a 1,0).
"%" divide por 100 (o indicador está em fração: 0.15 = 15%); régua que mistura chaves com e sem
"%" é erro.

Bordas: o comparador manda no seu lado (">=20%" inclui 20%; ">3.5" deixa 3,5 para a de baixo).
Borda entre dois intervalos "a-b" fica com a faixa de NOTA MAIOR (VETO conta como a menor). É a
única regra que concorda com todos os comparadores explícitos das réguas, nos dois sentidos de
"melhor": ROIC 15% -> "15-20%" (8, não 6); dívida/EBITDA 2,0 -> "1.0-2.0" (6, não 4); eficiência
50% -> "40-50%" (7, não 4). Notas iguais: a de cima.

As faixas precisam cobrir a reta toda, sem buraco nem sobreposição: senão ValueError.
"""

import itertools
import re
from collections.abc import Sequence
from dataclasses import dataclass
from decimal import Decimal

from trader_ai.calculo.contas import GrupoRubrica
from trader_ai.config.rubricas import Faixas, Rubricas

_NUM = r"(-?\d+(?:\.\d+)?)"
_COMPARADOR = re.compile(rf"^(>=|<=|>|<)\s*{_NUM}\s*(%?)$")
_INTERVALO = re.compile(rf"^{_NUM}\s*%?\s*(?:-|a)\s*{_NUM}\s*(%?)$")
_NOMEADAS = {"caixa líquido", "negativo"}  # valor < 0
VETO = "VETO"


@dataclass(frozen=True, slots=True)
class Faixa:
    """Intervalo de uma régua. None nos limites = infinito. nota None = VETO."""

    rotulo: str
    nota: int | None
    minimo: Decimal | None
    maximo: Decimal | None
    inclui_minimo: bool
    inclui_maximo: bool

    def contem(self, valor: Decimal) -> bool:
        if self.minimo is not None and (
            valor < self.minimo or (valor == self.minimo and not self.inclui_minimo)
        ):
            return False
        return self.maximo is None or (
            valor < self.maximo or (valor == self.maximo and self.inclui_maximo)
        )


@dataclass
class _Bruta:
    rotulo: str
    nota: int | None
    minimo: Decimal | None
    maximo: Decimal | None
    inclui_minimo: bool | None  # None = intervalo "a-b": decidido pela vizinha
    inclui_maximo: bool | None
    percentual: bool | None  # None = nomeada (vale para as duas unidades)


def _ler(rotulo: str, nota: int | str) -> _Bruta:
    valor_nota = None if nota == VETO else int(nota)
    texto = rotulo.strip().lower()
    if texto in _NOMEADAS:
        return _Bruta(rotulo, valor_nota, None, Decimal(0), None, False, None)
    if m := _COMPARADOR.match(texto):
        op, numero, pct = m.groups()
        x = Decimal(numero) / (100 if pct else 1)
        if op.startswith(">"):
            return _Bruta(rotulo, valor_nota, x, None, op == ">=", None, bool(pct))
        return _Bruta(rotulo, valor_nota, None, x, None, op == "<=", bool(pct))
    if m := _INTERVALO.match(texto):
        a, b, _ = m.groups()
        pct = "%" in texto
        lo, hi = (Decimal(v) / (100 if pct else 1) for v in (a, b))
        if lo >= hi:
            raise ValueError(f"faixa {rotulo!r}: início {a} não é menor que o fim {b}")
        return _Bruta(rotulo, valor_nota, lo, hi, None, None, bool(pct))
    raise ValueError(f"faixa {rotulo!r}: formato desconhecido")


def interpretar_faixas(faixas: Faixas) -> tuple[Faixa, ...]:
    """Chaves do YAML -> intervalos ordenados, cobrindo a reta toda. ValueError se ambíguo."""
    if not faixas:
        raise ValueError("régua sem faixas")
    brutas = [_ler(r, n) for r, n in faixas.items()]
    unidades = {b.percentual for b in brutas if b.percentual is not None}
    if len(unidades) > 1:
        raise ValueError(f"faixas {list(faixas)}: mistura valores com e sem %")
    if any(b.percentual is None for b in brutas):  # nomeada (< 0) presente
        for b in brutas:
            if b.percentual is not None and b.minimo is None:
                b.minimo = Decimal(0)  # "<=1.0" ao lado de "caixa líquido" = de 0 a 1,0
                if b.maximo is not None and b.maximo <= 0:
                    raise ValueError(
                        f"faixa {b.rotulo!r} só tem valores < 0, já cobertos pela nomeada"
                    )

    brutas.sort(key=lambda b: (b.minimo is not None, b.minimo or 0))
    if brutas[0].minimo is not None:
        raise ValueError(f"faixas {list(faixas)}: buraco abaixo de {brutas[0].minimo}")
    if brutas[-1].maximo is not None:
        raise ValueError(f"faixas {list(faixas)}: buraco acima de {brutas[-1].maximo}")
    for baixo, cima in itertools.pairwise(brutas):
        _fechar_borda(baixo, cima)
    return tuple(
        Faixa(b.rotulo, b.nota, b.minimo, b.maximo, bool(b.inclui_minimo), bool(b.inclui_maximo))
        for b in brutas
    )


def _fechar_borda(baixo: _Bruta, cima: _Bruta) -> None:
    par = f"{baixo.rotulo!r} e {cima.rotulo!r}"
    if baixo.maximo is None or cima.minimo is None or baixo.maximo > cima.minimo:
        raise ValueError(f"faixas {par} se sobrepõem")
    if baixo.maximo < cima.minimo:
        raise ValueError(f"buraco entre as faixas {par}")
    if baixo.inclui_maximo is not None and cima.inclui_minimo is not None:
        if baixo.inclui_maximo == cima.inclui_minimo:
            erro = "se sobrepõem" if baixo.inclui_maximo else "deixam buraco"
            raise ValueError(f"faixas {par} {erro} em {cima.minimo}")
    elif baixo.inclui_maximo is not None:
        cima.inclui_minimo = not baixo.inclui_maximo
    elif cima.inclui_minimo is not None:
        baixo.inclui_maximo = not cima.inclui_minimo
    else:  # dois intervalos "a-b": a borda fica com a nota maior (VETO = menor)
        nota_baixo, nota_cima = (-1 if b.nota is None else b.nota for b in (baixo, cima))
        baixo.inclui_maximo = nota_baixo > nota_cima
        cima.inclui_minimo = not baixo.inclui_maximo


def faixa_do_valor(faixas: Sequence[Faixa], valor: Decimal) -> Faixa:
    """A faixa que contém o valor (as faixas de `interpretar_faixas` cobrem a reta toda)."""
    return next(f for f in faixas if f.contem(valor))


def validar_reguas(rubricas: Rubricas) -> int:
    """Interpreta todas as faixas da rubrica (`validar-config`). Devolve quantas réguas há."""
    grupos = {
        **{f"fundamentalista.{g}": getattr(rubricas.fundamentalista, g) for g in GrupoRubrica},
        "valuation": rubricas.valuation,
        "comportamental": rubricas.comportamental,
    }
    total = 0
    for nome_grupo, grupo in grupos.items():
        for nome, sub in grupo.subcriterios.items():
            for campo, faixas in (("faixas", sub.faixas), ("faixas_margem", sub.faixas_margem)):
                if faixas:
                    try:
                        interpretar_faixas(faixas)
                    except ValueError as e:
                        raise ValueError(f"{nome_grupo}.{nome}.{campo}: {e}") from e
                    total += 1
    return total
