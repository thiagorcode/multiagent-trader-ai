"""Adaptador da API SGS do Banco Central para a porta FonteMacro.

API: https://api.bcb.gov.br/dados/serie/bcdata.sgs.{codigo}/dados?formato=json
Comportamentos observados na API real (dez/2026) e tratados aqui:
- datas "dd/mm/aaaa" e valores como texto ("13.75"): convertidos para date e Decimal exato;
- séries diárias exigem dataInicial e janela de no máximo 10 anos: quebramos em janelas;
- período sem dados responde 404 com "Value(s) not found": vira lista vazia, não erro;
- o endpoint /ultimos/N devolve 304 vazio para algumas séries: não é usado.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from decimal import Decimal, InvalidOperation
from typing import Any

from trader_ai.coletor.http import ClienteHttp
from trader_ai.interfaces import ErroFonte, IndicadorMacro, IndicadorNaoSuportado, PontoMacro

URL = "https://api.bcb.gov.br/dados/serie/bcdata.sgs.{codigo}/dados"
SEM_DADOS = "Value(s) not found"
JANELA_MAX = timedelta(days=3600)  # < 10 anos, com folga para anos bissextos


@dataclass(frozen=True)
class SerieSgs:
    codigo: int
    descricao: str


# Vocabulário do domínio -> código do SGS. Só este arquivo conhece os códigos.
SERIES: dict[IndicadorMacro, SerieSgs] = {
    IndicadorMacro.SELIC_META: SerieSgs(432, "Meta Selic definida pelo Copom, % a.a."),
    IndicadorMacro.CDI_DIARIO: SerieSgs(12, "Taxa DI (CDI), % ao dia"),
    IndicadorMacro.IPCA_MENSAL: SerieSgs(433, "IPCA, variação % mensal"),
    IndicadorMacro.USD_BRL: SerieSgs(1, "Dólar comercial (venda), R$/US$"),
    IndicadorMacro.IBC_BR: SerieSgs(24364, "IBC-Br dessazonalizado"),
    IndicadorMacro.CONCESSOES_CREDITO: SerieSgs(20631, "Concessões de crédito total, R$ mi"),
    IndicadorMacro.INADIMPLENCIA: SerieSgs(21082, "Inadimplência da carteira de crédito, %"),
}


class FonteBcbSgs:
    """Satisfaz FonteMacro (Protocol) sem herdar dela: basta ter os mesmos métodos."""

    def __init__(self, http: ClienteHttp) -> None:
        self._http = http

    def suporta(self) -> frozenset[IndicadorMacro]:
        return frozenset(SERIES)

    def serie(self, indicador: IndicadorMacro, inicio: date, fim: date) -> Sequence[PontoMacro]:
        if indicador not in SERIES:
            raise IndicadorNaoSuportado(f"SGS não publica {indicador}")
        if inicio > fim:
            return []
        codigo = SERIES[indicador].codigo
        pontos: list[PontoMacro] = []
        for ini, fi in _janelas(inicio, fim):
            # Em séries mensais a API inclui o mês que CONTÉM a data inicial (ponto do dia 1,
            # anterior ao pedido). Sem filtrar por janela, o ponto da fronteira entre duas
            # janelas viria duplicado.
            pontos.extend(
                p for p in self._janela(indicador, codigo, ini, fi) if ini <= p.data <= fi
            )
        return _sem_duplicatas(codigo, pontos)

    def _janela(
        self, indicador: IndicadorMacro, codigo: int, inicio: date, fim: date
    ) -> list[PontoMacro]:
        resposta = self._http.get_json(
            URL.format(codigo=codigo),
            params={
                "formato": "json",
                "dataInicial": inicio.strftime("%d/%m/%Y"),
                "dataFinal": fim.strftime("%d/%m/%Y"),
            },
            aceitar=frozenset({200, 404}),
        )
        if resposta.status == 404:
            if SEM_DADOS in str(resposta.corpo):
                return []
            raise ErroFonte(f"SGS {codigo}: 404 inesperado: {str(resposta.corpo)[:200]}")
        return [_ponto(indicador, codigo, item) for item in _lista(codigo, resposta.corpo)]


def _janelas(inicio: date, fim: date) -> list[tuple[date, date]]:
    janelas = []
    atual = inicio
    while atual <= fim:
        fim_janela = min(atual + JANELA_MAX, fim)
        janelas.append((atual, fim_janela))
        atual = fim_janela + timedelta(days=1)
    return janelas


def _sem_duplicatas(codigo: int, pontos: list[PontoMacro]) -> list[PontoMacro]:
    """Ordena por data. Repetição com valor igual é descartada; com valor diferente é erro:
    seria dado contraditório, e escolher um em silêncio esconderia o problema."""
    por_data: dict[date, PontoMacro] = {}
    for p in pontos:
        anterior = por_data.get(p.data)
        if anterior is not None and anterior.valor != p.valor:
            raise ErroFonte(
                f"SGS {codigo}: {p.data} veio duas vezes com valores diferentes "
                f"({anterior.valor} e {p.valor})"
            )
        por_data[p.data] = p
    return [por_data[d] for d in sorted(por_data)]


def _lista(codigo: int, corpo: Any) -> list[Any]:
    if not isinstance(corpo, list):
        raise ErroFonte(f"SGS {codigo}: esperada uma lista, veio {type(corpo).__name__}")
    return corpo


def _ponto(indicador: IndicadorMacro, codigo: int, item: Any) -> PontoMacro:
    # Falha alto em vez de pular: um item malformado pode indicar mudança no formato da API.
    try:
        data = datetime.strptime(item["data"], "%d/%m/%Y").date()
        valor = Decimal(item["valor"])  # do texto: exato, sem passar por float
    except (KeyError, TypeError, ValueError, InvalidOperation) as e:
        raise ErroFonte(f"SGS {codigo}: item inválido {item!r}") from e
    if not valor.is_finite():
        raise ErroFonte(f"SGS {codigo}: valor não finito {item!r}")
    return PontoMacro(indicador=indicador, data=data, valor=valor, fonte=f"bcb_sgs:{codigo}")
