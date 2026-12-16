"""Adaptador do cadastro de companhias abertas da CVM (dados abertos) para a porta FonteCadastro.

Arquivo: https://dados.cvm.gov.br/dados/CIA_ABERTA/CAD/DADOS/cad_cia_aberta.csv (latin-1, ";").
Observado em dez/2026: ~2,7 mil linhas, um CNPJ pode aparecer mais de uma vez (registro antigo
CANCELADA ao lado do ATIVO, ou dois registros ATIVO iguais por mercado). Ficam as não canceladas;
duplicata igual é descartada; duplicata com setor/nome/código diferentes é erro da fonte.
"""

import csv
import io
from collections.abc import Sequence

from trader_ai.coletor.http import ClienteHttp
from trader_ai.interfaces import EmpresaCadastro, ErroFonte

URL = "https://dados.cvm.gov.br/dados/CIA_ABERTA/CAD/DADOS/cad_cia_aberta.csv"
COLUNAS = frozenset({"CNPJ_CIA", "DENOM_SOCIAL", "CD_CVM", "SETOR_ATIV", "SIT"})


class FonteCvmCadastro:
    """Satisfaz FonteCadastro (Protocol) sem herdar dela."""

    def __init__(self, http: ClienteHttp) -> None:
        self._http = http

    def empresas(self) -> Sequence[EmpresaCadastro]:
        return ler_cadastro(self._http.get_bytes(URL))


def ler_cadastro(conteudo: bytes) -> list[EmpresaCadastro]:
    try:
        leitor = csv.DictReader(io.StringIO(conteudo.decode("latin-1")), delimiter=";")
        if not set(leitor.fieldnames or ()) >= COLUNAS:
            raise ErroFonte(f"cadastro CVM sem as colunas {sorted(COLUNAS)}")
        empresas: dict[str, EmpresaCadastro] = {}
        for r in leitor:
            if None in r.values():  # linha curta: download truncado ou quebra dentro do nome
                raise ErroFonte(f"cadastro CVM: linha {leitor.line_num} incompleta")
            if r["SIT"] == "CANCELADA" or not r["SETOR_ATIV"].strip():
                continue
            e = EmpresaCadastro(
                cnpj=r["CNPJ_CIA"].strip(),
                cd_cvm=r["CD_CVM"].strip(),
                nome=r["DENOM_SOCIAL"].strip(),
                setor=r["SETOR_ATIV"].strip(),
                fonte="cvm:cad_cia_aberta",
            )
            anterior = empresas.setdefault(e.cnpj, e)
            if anterior != e:
                raise ErroFonte(f"cadastro CVM: {e.cnpj} com dois registros diferentes")
    except csv.Error as erro:
        raise ErroFonte(f"cadastro CVM inválido: {erro}") from erro
    if not empresas:
        raise ErroFonte("cadastro CVM vazio")
    return list(empresas.values())
