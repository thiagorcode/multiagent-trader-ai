"""Adaptador do FCA (Formulário Cadastral) da CVM para a porta FonteCodigosNegociacao.

Arquivo: https://dados.cvm.gov.br/dados/CIA_ABERTA/DOC/FCA/DADOS/fca_cia_aberta_{ano}.zip, CSV
`fca_cia_aberta_valor_mobiliario_{ano}.csv` (latin-1, ";"): um valor mobiliário por linha, com
CNPJ_Companhia, Codigo_Negociacao e Data_Inicio_Listagem. Observado em dez/2026:
- o código é digitado pela companhia: há lixo ("NÃO HÁ", "N/A", "0000", "ADR", "25585") e
  minúsculas ("tgma3"). Fica só o que parece ticker da B3 (4 caracteres + 1-2 dígitos);
  os que faltam (CSNA3, CMIN3, BPAC11, MBRF3) vão por config/cadastro_ativos.yaml.
- Data_Fim_Negociacao não é confiável (CEAB3 com fim em 2019 e negociando): ignorada.
- um documento (Data_Referencia, Versao) por CNPJ e ano; se vier mais de um, vale o último.
Lê o ano anterior e o atual (o atual prevalece): o FCA anual é entregue até maio, então no
começo do ano o arquivo atual pode vir vazio (aceito, desde que o anterior tenha linhas).
shortcut: se o arquivo do ano atual ainda não existir (HTTP 404 nos primeiros dias de janeiro),
a coleta falha; tratar o 404 do ano atual se isso acontecer.
"""

import csv
import io
import logging
import re
import zipfile
import zlib
from collections.abc import Sequence
from datetime import date

from trader_ai.coletor.http import ClienteHttp
from trader_ai.interfaces import CodigoNegociacao, ErroFonte

log = logging.getLogger(__name__)

URL = "https://dados.cvm.gov.br/dados/CIA_ABERTA/DOC/FCA/DADOS/fca_cia_aberta_{ano}.zip"
COLUNAS = frozenset(
    {"CNPJ_Companhia", "Data_Referencia", "Versao", "Nome_Empresarial", "Valor_Mobiliario"}
    | {"Codigo_Negociacao", "Mercado", "Data_Inicio_Listagem"}
)
ACOES = frozenset({"Ações Ordinárias", "Ações Preferenciais", "Units"})
TICKER = re.compile(r"[A-Z][A-Z0-9]{3}\d{1,2}")  # B3SA3 tem dígito no meio


class FonteCvmFca:
    """Satisfaz FonteCodigosNegociacao (Protocol) sem herdar dela."""

    def __init__(self, http: ClienteHttp, hoje: date) -> None:
        self._http = http
        self._ano = hoje.year

    def codigos(self) -> Sequence[CodigoNegociacao]:
        por_ticker: dict[str, CodigoNegociacao] = {}
        for ano in (self._ano - 1, self._ano):  # o ano atual sobrescreve o anterior
            conteudo = self._http.get_bytes(URL.format(ano=ano))
            atual = ano == self._ano
            por_ticker.update({c.ticker: c for c in ler_fca(ano, conteudo, aceitar_vazio=atual)})
        return list(por_ticker.values())


def ler_fca(ano: int, conteudo: bytes, aceitar_vazio: bool = False) -> list[CodigoNegociacao]:
    nome = f"fca_cia_aberta_valor_mobiliario_{ano}.csv"
    try:
        with zipfile.ZipFile(io.BytesIO(conteudo)) as z:
            if nome not in z.namelist():
                raise ErroFonte(f"FCA {ano}: falta {nome} no ZIP")
            texto = z.read(nome).decode("latin-1")
        linhas = list(csv.DictReader(io.StringIO(texto, newline=""), delimiter=";"))
        if linhas and (faltando := COLUNAS - set(linhas[0])):
            raise ErroFonte(f"FCA {ano}: colunas ausentes {sorted(faltando)}")
        if not linhas and aceitar_vazio:
            return []
        return _codigos(ano, linhas)
    except (zipfile.BadZipFile, zlib.error, EOFError, ValueError, csv.Error) as e:
        raise ErroFonte(f"FCA {ano}: arquivo inválido ({e})") from e


def _codigos(ano: int, linhas: list[dict[str, str]]) -> list[CodigoNegociacao]:
    if not linhas:
        raise ErroFonte(f"FCA {ano}: vazio")
    if any(None in x.values() for x in linhas):
        raise ErroFonte(f"FCA {ano}: linha incompleta (download truncado?)")
    ultimo_doc: dict[str, tuple[str, int]] = {}
    for x in linhas:
        doc = (x["Data_Referencia"], int(x["Versao"]))
        ultimo_doc[x["CNPJ_Companhia"]] = max(doc, ultimo_doc.get(x["CNPJ_Companhia"], doc))

    por_ticker: dict[str, CodigoNegociacao] = {}
    conflitantes: set[str] = set()
    for x in linhas:
        cnpj = x["CNPJ_Companhia"].strip()
        ticker = x["Codigo_Negociacao"].strip().upper()
        if (
            (x["Data_Referencia"], int(x["Versao"])) != ultimo_doc[x["CNPJ_Companhia"]]
            or x["Valor_Mobiliario"] not in ACOES
            or x["Mercado"] != "Bolsa"
            or not TICKER.fullmatch(ticker)
        ):
            continue
        listagem = x["Data_Inicio_Listagem"].strip()
        novo = CodigoNegociacao(
            ticker=ticker,
            cnpj=cnpj,
            nome=x["Nome_Empresarial"].strip(),
            inicio_listagem=date.fromisoformat(listagem) if listagem else None,
            fonte=f"cvm:fca_{ano}",
        )
        anterior = por_ticker.setdefault(ticker, novo)
        if anterior.cnpj != cnpj:
            conflitantes.add(ticker)
        elif anterior.inicio_listagem is None or (
            novo.inicio_listagem and novo.inicio_listagem < anterior.inicio_listagem
        ):
            por_ticker[ticker] = novo  # mesmo ticker repetido: a listagem mais antiga
    for ticker in sorted(conflitantes):
        # um código errado de uma companhia não deve impedir a carga das outras
        log.warning("FCA %s: %s declarado por mais de um CNPJ, ignorado", ano, ticker)
    codigos = [c for t, c in por_ticker.items() if t not in conflitantes]
    if not codigos:  # linhas sem nenhuma ação em bolsa: formato mudou (ex.: textos de Mercado)
        raise ErroFonte(f"FCA {ano}: {len(linhas)} linhas, nenhum código de ação em bolsa")
    return codigos
