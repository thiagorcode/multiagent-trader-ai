"""Adaptador do Boletim Focus (API Olinda do Banco Central) para a porta FonteExpectativas.

API: https://olinda.bcb.gov.br/olinda/servico/Expectativas/versao/v1/odata/ExpectativasMercadoAnuais
Protocolo OData: filtros vão no parâmetro `$filter`, colunas em `$select`.
Comportamentos observados na API real (dez/2026) e tratados aqui:
- uma linha por indicador x data da pesquisa x ano de referência ("2027", texto);
- `baseCalculo` 0 = respostas dos últimos 30 dias (o número que o Focus divulga); 1 = 4 dias;
- números vêm como número JSON (float): convertidos com Decimal(str(x)), que devolve o texto
  mais curto que representa o float, ou seja, o número publicado (5.3188 -> Decimal("5.3188"));
- período sem dados responde 200 com lista vazia;
- espaço na query precisa ser %20: com "+" (padrão de formulário) a API responde 400;
- não pagina (IPCA desde 2010 = 21 mil linhas numa resposta). Se um dia vier `@odata.nextLink`,
  a resposta está incompleta: falhamos em vez de gravar metade em silêncio.
"""

from collections.abc import Sequence
from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Any
from urllib.parse import quote, urlencode

from trader_ai.coletor.http import ClienteHttp
from trader_ai.interfaces import ErroFonte, ExpectativaAnual, IndicadorFocus

URL = (
    "https://olinda.bcb.gov.br/olinda/servico/Expectativas/versao/v1/odata/"
    "ExpectativasMercadoAnuais"
)

# Vocabulário do domínio -> nome do indicador na API. Só este arquivo conhece esses nomes.
INDICADORES: dict[IndicadorFocus, str] = {
    IndicadorFocus.IPCA: "IPCA",
    IndicadorFocus.SELIC: "Selic",
    IndicadorFocus.CAMBIO: "Câmbio",
    IndicadorFocus.PIB: "PIB Total",
    IndicadorFocus.RESULTADO_PRIMARIO: "Resultado primário",
}


class FonteBcbFocus:
    """Satisfaz FonteExpectativas (Protocol) sem herdar dela."""

    def __init__(self, http: ClienteHttp) -> None:
        self._http = http

    def expectativas_anuais(
        self, indicador: IndicadorFocus, inicio: date, fim: date
    ) -> Sequence[ExpectativaAnual]:
        if inicio > fim:
            return []
        nome = INDICADORES[indicador]
        consulta = {
            "$filter": (
                f"Indicador eq '{nome}' and baseCalculo eq 0"
                f" and Data ge '{inicio.isoformat()}' and Data le '{fim.isoformat()}'"
            ),
            "$select": "Data,DataReferencia,Mediana,numeroRespondentes",
            "$format": "json",
        }
        # A query vai pronta na URL, com espaço como %20. Via `params`, o httpx codificaria
        # espaço como "+", que a Olinda não decodifica: o filtro quebra com HTTP 400.
        resposta = self._http.get_json(f"{URL}?{urlencode(consulta, quote_via=quote)}")
        itens = _itens(nome, resposta.corpo)
        return _sem_duplicatas(nome, [_expectativa(indicador, nome, item) for item in itens])


def _itens(nome: str, corpo: Any) -> list[Any]:
    if not isinstance(corpo, dict) or not isinstance(corpo.get("value"), list):
        raise ErroFonte(f"Focus {nome}: esperado objeto com 'value', veio {str(corpo)[:200]}")
    if "@odata.nextLink" in corpo:
        raise ErroFonte(f"Focus {nome}: resposta paginada (incompleta); ajustar o adaptador")
    itens: list[Any] = corpo["value"]
    return itens


def _expectativa(indicador: IndicadorFocus, nome: str, item: Any) -> ExpectativaAnual:
    # Falha alto em vez de pular: um item malformado pode indicar mudança no formato da API.
    try:
        data = date.fromisoformat(item["Data"])
        ano = int(item["DataReferencia"])
        mediana = _decimal(item["Mediana"])
        respondentes = item.get("numeroRespondentes")
        if respondentes is not None:
            respondentes = int(respondentes)
    except (KeyError, TypeError, ValueError, InvalidOperation) as e:
        raise ErroFonte(f"Focus {nome}: item inválido {item!r}") from e
    return ExpectativaAnual(
        indicador=indicador,
        data=data,
        ano_referencia=ano,
        mediana=mediana,
        respondentes=respondentes,
        fonte="bcb_focus",
    )


def _decimal(numero: Any) -> Decimal:
    if isinstance(numero, bool) or not isinstance(numero, int | float):
        raise TypeError(f"esperado número, veio {numero!r}")
    valor = Decimal(str(numero))
    if not valor.is_finite():
        raise ValueError(f"número não finito {numero!r}")
    return valor


def _sem_duplicatas(nome: str, itens: list[ExpectativaAnual]) -> list[ExpectativaAnual]:
    """Ordena por (data, ano). Repetição igual é descartada; diferente é erro (dado contraditório,
    e o upsert do Postgres recusaria a mesma chave duas vezes no mesmo comando)."""
    por_chave: dict[tuple[date, int], ExpectativaAnual] = {}
    for e in itens:
        chave = (e.data, e.ano_referencia)
        anterior = por_chave.get(chave)
        if anterior is not None and anterior != e:
            raise ErroFonte(f"Focus {nome}: {chave} veio duas vezes com valores diferentes")
        por_chave[chave] = e
    return [por_chave[k] for k in sorted(por_chave)]
