"""Adaptador do fechamento diário dos índices da B3 para a porta FonteBenchmarks.

API pública da B3 (estatísticas históricas do índice, mesma família da carteira teórica):
https://sistemaswebb3-listados.b3.com.br/indexStatisticsProxy/IndexCall/GetPortfolioDay/
seguida de {"index", "language", "year"} em JSON codificado em base64. Observado em dez/2026:
- um ano por chamada: `results` tem 31 linhas (`day` 1..31, exigido) e colunas
  `rateValue1..12` (mês);
  null = sem pregão (ou dia futuro/inexistente); `min` e `max` são resumos e ficam de fora;
- números em formato brasileiro: "162.465,66".
Valor com data impossível (ex.: 30/02) falha alto: o formato da API teria mudado.
"""

import base64
import json
from collections.abc import Sequence
from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Any

from trader_ai.coletor.http import ClienteHttp
from trader_ai.interfaces import ErroFonte, IndiceB3, PontoBenchmark

URL = "https://sistemaswebb3-listados.b3.com.br/indexStatisticsProxy/IndexCall/GetPortfolioDay/"
FONTE = "b3_indices_historico"


class FonteB3Benchmarks:
    """Satisfaz FonteBenchmarks (Protocol) sem herdar dela."""

    def __init__(self, http: ClienteHttp) -> None:
        self._http = http

    def fechamentos(self, indice: IndiceB3, inicio: date, fim: date) -> Sequence[PontoBenchmark]:
        pontos: list[PontoBenchmark] = []
        for ano in range(inicio.year, fim.year + 1):
            pedido = {"index": indice.value, "language": "pt-br", "year": str(ano)}
            codigo = base64.b64encode(json.dumps(pedido).encode()).decode()
            corpo = self._http.get_json(URL + codigo).corpo
            pontos.extend(p for p in ler_ano(indice, ano, corpo) if inicio <= p.data <= fim)
        return sorted(pontos, key=lambda p: p.data)


def ler_ano(indice: IndiceB3, ano: int, corpo: Any) -> list[PontoBenchmark]:
    pontos = []
    try:
        dias = [int(linha["day"]) for linha in corpo["results"]]
        if dias != list(range(1, 32)):
            raise ValueError(f"esperados os dias 1..31, vieram {dias}")
        for linha in corpo["results"]:
            for mes in range(1, 13):
                texto = linha[f"rateValue{mes}"]
                if texto is None:
                    continue
                valor = Decimal(texto.replace(".", "").replace(",", "."))
                if not valor.is_finite() or valor <= 0:
                    raise ValueError(texto)
                data = date(ano, mes, int(linha["day"]))  # ValueError se a data não existe
                pontos.append(PontoBenchmark(indice.value, data, valor, FONTE))
    except (KeyError, TypeError, AttributeError, ValueError, InvalidOperation) as e:
        raise ErroFonte(f"{indice} {ano}: resposta inesperada ({e!r}) {str(corpo)[:200]}") from e
    if len({p.data for p in pontos}) != len(pontos):
        raise ErroFonte(f"{indice} {ano}: dia repetido")
    return pontos
