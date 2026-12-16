"""Adaptador dos demonstrativos financeiros da CVM (dados abertos) para a porta FonteBalancos.

Arquivos: https://dados.cvm.gov.br/dados/CIA_ABERTA/DOC/{DFP|ITR}/DADOS/{dfp|itr}_cia_aberta_{ano}.zip
Um ZIP por ano com um CSV por demonstrativo, consolidado (_con) e individual (_ind). Observado em
dez/2026: separador ";", latin-1, valores em "MIL" ou "UNIDADE" (ESCALA_MOEDA), uma só versão
por documento no arquivo, e algumas linhas duplicadas com o mesmo valor.

Decisões:
- só ORDEM_EXERC "ÚLTIMO" (o período do documento); "PENÚLTIMO" é o ano anterior, já lido do
  arquivo daquele ano. shortcut: reapresentações do ano anterior feitas no documento seguinte
  ficam de fora; ler o PENÚLTIMO se a conferência mostrar divergência relevante.
- consolidado quando o documento tem; individual só para quem não publica consolidado.
- no ITR a DRE/DVA vêm duas vezes por conta: o trimestre e o acumulado do ano (DT_INI_EXERC
  diferente); as duas ficam, distinguidas por `inicio`.
"""

import csv
import io
import logging
import zipfile
import zlib
from collections.abc import Iterable, Sequence
from datetime import date
from decimal import Decimal, InvalidOperation

from trader_ai.coletor.http import ClienteHttp
from trader_ai.interfaces import ErroFonte, LinhaDemonstrativo

log = logging.getLogger(__name__)

URL = "https://dados.cvm.gov.br/dados/CIA_ABERTA/DOC/{DOC}/DADOS/{doc}_cia_aberta_{ano}.zip"
DEMONSTRATIVOS = ("BPA", "BPP", "DRE", "DFC_MI", "DFC_MD", "DVA")
ESCALAS = {"MIL": 1000, "UNIDADE": 1}
COLUNAS = frozenset(
    {"CNPJ_CIA", "CD_CVM", "DT_REFER", "VERSAO", "MOEDA", "ESCALA_MOEDA", "ORDEM_EXERC"}
    | {"CD_CONTA", "DS_CONTA", "VL_CONTA"}
)

type Chave = tuple[str, date, date, str, str]


class FonteCvmBalancos:
    """Satisfaz FonteBalancos (Protocol) sem herdar dela."""

    def __init__(self, http: ClienteHttp) -> None:
        self._http = http

    def demonstrativos(self, ano: int, trimestral: bool) -> Sequence[LinhaDemonstrativo]:
        doc = "itr" if trimestral else "dfp"
        conteudo = self._http.get_bytes(URL.format(DOC=doc.upper(), doc=doc, ano=ano))
        return ler_zip(doc, ano, conteudo)


def ler_zip(doc: str, ano: int, conteudo: bytes) -> list[LinhaDemonstrativo]:
    linhas: list[LinhaDemonstrativo] = []
    com_consolidado: set[tuple[str, date]] = set()
    try:
        with zipfile.ZipFile(io.BytesIO(conteudo)) as z:
            nomes = set(z.namelist())
            for consolidado in (True, False):  # consolidados primeiro: decidem quem pula o _ind
                for demonstrativo in DEMONSTRATIVOS:
                    sufixo = "con" if consolidado else "ind"
                    nome = f"{doc}_cia_aberta_{demonstrativo}_{sufixo}_{ano}.csv"
                    if nome not in nomes:
                        raise ErroFonte(f"{doc.upper()} {ano}: falta {nome} no ZIP")
                    with z.open(nome) as bruto:
                        texto = io.TextIOWrapper(bruto, encoding="latin-1", newline="")
                        for linha in ler_csv(
                            nome, demonstrativo, consolidado, texto, f"cvm:{doc}_{ano}"
                        ):
                            documento = (linha.cnpj, linha.data_referencia)
                            if consolidado:
                                com_consolidado.add(documento)
                            elif documento in com_consolidado:
                                continue
                            linhas.append(linha)
    # zlib.error: dado comprimido corrompido; EOFError: fluxo truncado; ValueError inclui
    # UnicodeDecodeError.
    # csv.Error (ex.: campo acima de 128 KB) não herda de ValueError.
    except (zipfile.BadZipFile, zlib.error, EOFError, ValueError, csv.Error) as e:
        raise ErroFonte(f"{doc.upper()} {ano}: arquivo inválido ({e})") from e
    return sem_duplicatas(linhas)


def ler_csv(
    nome: str, demonstrativo: str, consolidado: bool, arquivo: Iterable[str], fonte: str
) -> Iterable[LinhaDemonstrativo]:
    leitor = csv.DictReader(arquivo, delimiter=";")
    faltando = COLUNAS - set(leitor.fieldnames or ())
    if faltando:
        raise ErroFonte(f"{nome}: colunas ausentes {sorted(faltando)}")
    for numero, x in enumerate(leitor, start=2):
        if x["ORDEM_EXERC"] != "ÚLTIMO":
            continue
        try:
            if x["MOEDA"] != "REAL":
                raise ValueError(f"moeda {x['MOEDA']}")
            referencia = date.fromisoformat(x["DT_REFER"])
            yield LinhaDemonstrativo(
                cnpj=x["CNPJ_CIA"],
                cd_cvm=x["CD_CVM"],
                data_referencia=referencia,
                inicio=date.fromisoformat(x["DT_INI_EXERC"])
                if x.get("DT_INI_EXERC")
                else referencia,
                demonstrativo=demonstrativo,
                consolidado=consolidado,
                conta=x["CD_CONTA"],
                descricao=x["DS_CONTA"],
                valor=Decimal(x["VL_CONTA"]) * ESCALAS[x["ESCALA_MOEDA"]],
                versao=int(x["VERSAO"]),
                fonte=fonte,
            )
        except (KeyError, TypeError, ValueError, InvalidOperation) as e:
            raise ErroFonte(f"{nome}, linha {numero}: inválida ({e!r})") from e


def sem_duplicatas(linhas: list[LinhaDemonstrativo]) -> list[LinhaDemonstrativo]:
    """Duplicata idêntica é descartada. Se o mesmo documento traz a mesma conta com valores
    diferentes, o documento inteiro fica de fora com aviso: não dá para saber qual vale, e um
    erro de uma empresa não deve impedir a carga das outras."""
    vistas: dict[Chave, LinhaDemonstrativo] = {}
    conflitantes: set[tuple[str, date]] = set()
    for linha in linhas:
        chave = (linha.cnpj, linha.data_referencia, linha.inicio, linha.demonstrativo, linha.conta)
        anterior = vistas.setdefault(chave, linha)
        if anterior.valor != linha.valor:
            conflitantes.add((linha.cnpj, linha.data_referencia))
    for cnpj, data in sorted(conflitantes):
        log.warning("CVM: documento %s de %s com contas conflitantes, ignorado", cnpj, data)
    return [v for v in vistas.values() if (v.cnpj, v.data_referencia) not in conflitantes]
