"""Adaptador do IF.data (API Olinda do Banco Central) para a porta FontePrudencial.

API: https://olinda.bcb.gov.br/olinda/servico/IFDATA/versao/v1/odata/IfDataValores(...)
Parâmetros da função vão como alias OData: `@AnoMes=202506&@TipoInstituicao=1&@Relatorio='5'`.
Comportamentos observados na API real (dez/2026):
- TipoInstituicao 1 = conglomerados prudenciais (CodInst "C008...") e instituições independentes;
  é a entidade cujo capital o BCB regula e a que o release de resultados divulga;
- relatório 5 (Informações de Capital) tem Basileia e capital principal (frações: 0.165);
- relatório 16 (carteira por instrumentos financeiros) só existe a partir de 2025-03
  (Res. CMN 4.966): "Inadimplência" = "carteira ativa inadimplida arrastada" (atraso > 90 dias,
  saldo todo da operação) e "Total Geral". O mesmo relatório traz 148833 "Ativos problemáticos"
  (estágio 3 da 4.966: inclui reestruturados sem atraso), mais amplo; não é o NPL90 da rubrica.
  shortcut: "Total Geral" inclui o exterior (Itaú 2026-09: 387 de 1.211 bi) e não está provado
  que a inadimplida inclui; conferir a razão com o NPL90 do release antes de pontuar.
  Antes de 2025-03, o relatório 8 (níveis AA-H) só vinha para conglomerados financeiros
  (TipoInstituicao 2): outra definição e outra entidade, não usado;
- os códigos de conta mudam quando o leiaute muda (no relatório 1 mudaram em 2025): casamos pelo
  código e conferimos o nome; conta esperada ausente num relatório não vazio é erro;
- Saldo null acontece (instituição sem a informação): a linha é pulada, nunca vira 0;
- trimestre ainda não publicado responde 200 com lista vazia.
"""

import calendar
import logging
from collections.abc import Sequence
from datetime import date
from decimal import Decimal
from typing import Any
from urllib.parse import quote, urlencode

from trader_ai.coletor.http import ClienteHttp
from trader_ai.interfaces import ErroFonte, IndicadorPrudencial, MetricaPrudencial

log = logging.getLogger(__name__)

URL = (
    "https://olinda.bcb.gov.br/olinda/servico/IFDATA/versao/v1/odata/"
    "IfDataValores(AnoMes=@AnoMes,TipoInstituicao=@TipoInstituicao,Relatorio=@Relatorio)"
)
CONGLOMERADO_PRUDENCIAL = "1"
INICIO_RELATORIO_16 = date(2025, 3, 31)  # 1º trimestre sob a Res. CMN 4.966

# relatório -> conta -> (início do NomeColuna, métrica). Só este arquivo conhece esses códigos.
CONTAS: dict[str, dict[str, tuple[str, MetricaPrudencial]]] = {
    "5": {
        "79664": ("Índice de Basileia", MetricaPrudencial.INDICE_BASILEIA),
        "79659": ("Índice de Capital Principal", MetricaPrudencial.INDICE_CAPITAL_PRINCIPAL),
    },
    "16": {
        "148834": ("Inadimplência", MetricaPrudencial.CARTEIRA_INADIMPLIDA),
        "24454": ("Total Geral", MetricaPrudencial.CARTEIRA_CREDITO),
    },
}


class FonteBcbIfData:
    """Satisfaz FontePrudencial (Protocol) sem herdar dela."""

    def __init__(self, http: ClienteHttp) -> None:
        self._http = http

    def indicadores(self, fim_trimestre: date) -> Sequence[IndicadorPrudencial]:
        if fim_trimestre.month % 3 or fim_trimestre.day != _ultimo_dia(fim_trimestre):
            raise ValueError(f"{fim_trimestre} não é fim de trimestre")
        capital = self._relatorio(fim_trimestre, "5")
        if not capital:  # o relatório de capital sempre existe: vazio = trimestre não publicado
            return []
        carteira = self._relatorio(fim_trimestre, "16")
        if not carteira and fim_trimestre >= INICIO_RELATORIO_16:
            raise ErroFonte(f"IF.data {fim_trimestre:%Y%m}: capital publicado, carteira vazia")
        return capital + carteira

    def _relatorio(self, fim: date, relatorio: str) -> list[IndicadorPrudencial]:
        contas = CONTAS[relatorio]
        consulta = {
            "@AnoMes": fim.strftime("%Y%m"),
            "@TipoInstituicao": CONGLOMERADO_PRUDENCIAL,
            "@Relatorio": f"'{relatorio}'",
            "$filter": " or ".join(f"Conta eq '{c}'" for c in contas),
            "$select": "CodInst,AnoMes,Conta,NomeColuna,Saldo",
            "$format": "json",
        }
        # Query pronta na URL com espaço como %20 (a Olinda não aceita "+", ver bcb_focus).
        corpo = self._http.get_json(f"{URL}?{urlencode(consulta, quote_via=quote)}").corpo
        onde = f"IF.data {fim:%Y%m} relatório {relatorio}"
        itens = _itens(onde, corpo)
        if not itens:
            return []
        vistas = {item.get("Conta") for item in itens}
        if faltam := set(contas) - vistas:
            raise ErroFonte(f"{onde}: contas {sorted(faltam)} ausentes (leiaute mudou?)")
        resultado: dict[tuple[str, MetricaPrudencial], IndicadorPrudencial] = {}
        nulos = 0
        for item in itens:
            x = _indicador(onde, contas, fim, relatorio, item)
            if x is None:
                nulos += 1
                continue
            chave = (x.cod_inst, x.metrica)
            if resultado.setdefault(chave, x) != x:
                raise ErroFonte(f"{onde}: {chave} veio duas vezes com valores diferentes")
        if nulos:
            log.info("%s: %d saldos nulos pulados (instituição sem o dado)", onde, nulos)
        return list(resultado.values())


def _itens(onde: str, corpo: Any) -> list[Any]:
    if not isinstance(corpo, dict) or not isinstance(corpo.get("value"), list):
        raise ErroFonte(f"{onde}: esperado objeto com 'value', veio {str(corpo)[:200]}")
    if "@odata.nextLink" in corpo:
        raise ErroFonte(f"{onde}: resposta paginada (incompleta); ajustar o adaptador")
    itens: list[Any] = corpo["value"]
    if not all(isinstance(x, dict) and isinstance(x.get("Conta"), str) for x in itens):
        raise ErroFonte(f"{onde}: item sem objeto/Conta de texto na resposta")
    return itens


def _indicador(
    onde: str,
    contas: dict[str, tuple[str, MetricaPrudencial]],
    fim: date,
    relatorio: str,
    item: Any,
) -> IndicadorPrudencial | None:
    try:
        nome, metrica = contas[item["Conta"]]
        if not item["NomeColuna"].startswith(nome):
            raise ErroFonte(f"{onde}: conta {item['Conta']} agora é {item['NomeColuna']!r}")
        if item["AnoMes"] != f"{fim:%Y%m}":
            raise ErroFonte(f"{onde}: veio AnoMes {item['AnoMes']}")
        saldo = item["Saldo"]
        if saldo is None:
            return None
        if isinstance(saldo, bool) or not isinstance(saldo, int | float):
            raise TypeError(f"esperado número, veio {saldo!r}")
        valor = Decimal(str(saldo))  # texto mais curto do float = o número publicado
        if not valor.is_finite():
            raise ValueError(f"número não finito {saldo!r}")
        cod = str(item["CodInst"]).strip()
    except (KeyError, TypeError, ValueError, AttributeError) as e:
        raise ErroFonte(f"{onde}: item inválido {item!r}") from e
    return IndicadorPrudencial(cod, fim, metrica, valor, f"bcb_ifdata:{relatorio}")


def _ultimo_dia(d: date) -> int:
    return calendar.monthrange(d.year, d.month)[1]
