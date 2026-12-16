"""Adaptador da carteira teórica dos índices da B3 para a porta FonteIndices.

API pública da B3: https://sistemaswebb3-listados.b3.com.br/indexProxy/indexCall/GetPortfolioDay/
seguida do pedido em JSON codificado em base64. Observado em dez/2026:
- só publica a carteira do dia (data no cabeçalho, "15/12/26"); histórico se acumula coletando;
- paginado (`page.totalPages`); números em formato brasileiro: "0,562" (%) e "478.975.645".
Integridade: total de registros igual ao anunciado e soma das participações ~100%
(cada uma vem arredondada a 3 casas). Página faltando falha alto.
"""

import base64
import json
from collections.abc import Sequence
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from typing import Any

from trader_ai.coletor.http import ClienteHttp
from trader_ai.interfaces import ErroFonte, IndiceB3, ParticipacaoIndice

URL = "https://sistemaswebb3-listados.b3.com.br/indexProxy/indexCall/GetPortfolioDay/"
POR_PAGINA = 200
TOLERANCIA_SOMA = Decimal("0.1")  # pontos percentuais


class FonteB3Indices:
    """Satisfaz FonteIndices (Protocol) sem herdar dela."""

    def __init__(self, http: ClienteHttp) -> None:
        self._http = http

    def composicao(self, indice: IndiceB3) -> Sequence[ParticipacaoIndice]:
        itens: list[Any] = []
        pagina, total_paginas, total, data = 1, 1, 0, None
        while pagina <= total_paginas:
            corpo = self._pagina(indice, pagina)
            try:
                total_paginas = int(corpo["page"]["totalPages"])
                total = int(corpo["page"]["totalRecords"])
                data_pagina = datetime.strptime(corpo["header"]["date"], "%d/%m/%y").date()
                itens.extend(corpo["results"])
            except (KeyError, TypeError, ValueError) as e:
                raise ErroFonte(f"índice {indice}: resposta inesperada {str(corpo)[:200]}") from e
            if data is not None and data_pagina != data:
                raise ErroFonte(f"índice {indice}: carteira mudou de data entre páginas")
            data = data_pagina
            pagina += 1
        if data is None or len(itens) != total:
            raise ErroFonte(f"índice {indice}: {len(itens)} ações, a fonte anunciou {total}")
        participacoes = [_participacao(indice, data, item) for item in itens]
        soma = sum((p.participacao for p in participacoes), Decimal(0))
        if abs(soma - 100) > TOLERANCIA_SOMA:
            raise ErroFonte(f"índice {indice}: participações somam {soma}%, esperado ~100%")
        if len({p.ticker for p in participacoes}) != len(participacoes):
            raise ErroFonte(f"índice {indice}: ticker repetido na carteira")
        return participacoes

    def _pagina(self, indice: IndiceB3, pagina: int) -> Any:
        pedido = {
            "language": "pt-br",
            "pageNumber": pagina,
            "pageSize": POR_PAGINA,
            "index": indice.value,
            "segment": "1",
        }
        codigo = base64.b64encode(json.dumps(pedido).encode()).decode()
        return self._http.get_json(URL + codigo).corpo


def _participacao(indice: IndiceB3, data: date, item: Any) -> ParticipacaoIndice:
    try:
        participacao = Decimal(item["part"].replace(".", "").replace(",", "."))
        if not participacao.is_finite():  # "NaN" passaria e quebraria a soma fora do try
            raise ValueError(item["part"])
        return ParticipacaoIndice(
            indice=indice,
            data=data,
            ticker=item["cod"].strip(),
            participacao=participacao,
            quantidade_teorica=int(item["theoricalQty"].replace(".", "")),
            fonte="b3_indices",
        )
    except (KeyError, TypeError, AttributeError, ValueError, InvalidOperation) as e:
        raise ErroFonte(f"índice {indice}: item inválido {item!r}") from e
