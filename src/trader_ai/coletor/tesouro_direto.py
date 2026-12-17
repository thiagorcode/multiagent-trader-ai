"""Adaptador das taxas do Tesouro Direto (Tesouro Transparente, dados abertos) para FonteMacro.

Dataset "Taxas dos Títulos Ofertados pelo Tesouro Direto" (CKAN do Tesouro Transparente).
Observado em dez/2026: um CSV só com todo o histórico desde 2002 (~180 mil linhas, ~15 MB,
~6 s), ";" como separador, vírgula decimal, datas dd/mm/aaaa, cabeçalho
"Tipo Titulo;Data Vencimento;Data Base;Taxa Compra Manha;...". Taxas negativas existem (títulos
perto do vencimento, 2019) e são válidas.
"""

import csv
import io
from collections.abc import Sequence
from datetime import date, datetime
from decimal import Decimal, InvalidOperation

from trader_ai.coletor.http import ClienteHttp
from trader_ai.interfaces import ErroFonte, IndicadorMacro, IndicadorNaoSuportado, PontoMacro

URL = (
    "https://www.tesourotransparente.gov.br/ckan/dataset/df56aa42-484a-4a59-8184-7676580c81e3"
    "/resource/796d2059-14e9-44e3-80c9-2d9e30b405c1/download/precotaxatesourodireto.csv"
)
TITULO = "Tesouro IPCA+"  # NTN-B Principal (sem cupom); igualdade exata: exclui "com Juros"
TIPO, VENCIMENTO, DATA, TAXA = "Tipo Titulo", "Data Vencimento", "Data Base", "Taxa Compra Manha"
INDICADOR = IndicadorMacro.NTNB_JURO_REAL_LONGO


class FonteTesouroDireto:
    """Satisfaz FonteMacro (Protocol) sem herdar dela."""

    def __init__(self, http: ClienteHttp) -> None:
        self._http = http

    def suporta(self) -> frozenset[IndicadorMacro]:
        return frozenset({INDICADOR})

    def serie(self, indicador: IndicadorMacro, inicio: date, fim: date) -> Sequence[PontoMacro]:
        if indicador != INDICADOR:
            raise IndicadorNaoSuportado(f"Tesouro Direto não publica {indicador}")
        if inicio > fim:
            return []
        # shortcut: o dataset não tem filtro por data, baixa o histórico inteiro (~15 MB) a cada
        # coleta; trocar por fonte com filtro se o arquivo ficar pesado demais para o job diário.
        pontos = ler_ntnb_longa(self._http.get_bytes(URL))
        return [p for p in pontos if inicio <= p.data <= fim]


def ler_ntnb_longa(conteudo: bytes) -> list[PontoMacro]:
    """Por dia, a taxa de compra do Tesouro IPCA+ (sem cupom) de vencimento mais longo.

    REVISAR (definição do usuário, F3.2): vencimento mais longo ofertado no dia; se essa linha
    vier sem taxa de compra, o dia fica sem ponto (não cai para o 2º mais longo nem inventa).
    """
    # por dia: (vencimento, taxa ou None) do mais longo visto até agora
    longos: dict[date, tuple[date, Decimal | None]] = {}
    vistos: dict[tuple[date, date], Decimal | None] = {}
    try:
        leitor = csv.DictReader(io.StringIO(conteudo.decode("utf-8-sig")), delimiter=";")
        faltando = {TIPO, VENCIMENTO, DATA, TAXA} - set(leitor.fieldnames or ())
        if faltando:
            raise ErroFonte(f"Tesouro Direto: colunas ausentes {sorted(faltando)}")
        for r in leitor:
            if None in r.values() or None in r:  # linha curta ou longa: arquivo truncado/mudou
                raise ErroFonte(f"Tesouro Direto: linha {leitor.line_num} malformada")
            if r[TIPO].strip() != TITULO:
                continue
            vencimento, dia = _data(r[VENCIMENTO], leitor.line_num), _data(r[DATA], leitor.line_num)
            taxa = _taxa(r[TAXA].strip(), leitor.line_num)
            anterior = vistos.setdefault((dia, vencimento), taxa)
            if anterior != taxa:
                raise ErroFonte(
                    f"Tesouro Direto: {TITULO} {vencimento} em {dia} com duas taxas "
                    f"({anterior} e {taxa})"
                )
            # REVISAR: regra do usuário (F3.2), vencimento mais longo do dia, sem fallback
            if dia not in longos or vencimento > longos[dia][0]:
                longos[dia] = (vencimento, taxa)
    except (csv.Error, UnicodeDecodeError) as e:
        raise ErroFonte(f"Tesouro Direto: CSV inválido: {e}") from e
    if not longos:
        raise ErroFonte(f"Tesouro Direto: nenhuma linha de {TITULO}")
    return [
        PontoMacro(INDICADOR, dia, taxa, f"tesouro_direto:ipca+:{vencimento.isoformat()}")
        for dia, (vencimento, taxa) in sorted(longos.items())
        if taxa is not None
    ]


def _data(texto: str, linha: int) -> date:
    try:
        return datetime.strptime(texto.strip(), "%d/%m/%Y").date()
    except ValueError as e:
        raise ErroFonte(f"Tesouro Direto: data inválida {texto!r} na linha {linha}") from e


def _taxa(texto: str, linha: int) -> Decimal | None:
    if not texto:
        return None
    try:
        valor = Decimal(texto.replace(",", "."))  # do texto: exato, sem passar por float
    except InvalidOperation as e:
        raise ErroFonte(f"Tesouro Direto: taxa inválida {texto!r} na linha {linha}") from e
    if not valor.is_finite():
        raise ErroFonte(f"Tesouro Direto: taxa não finita {texto!r} na linha {linha}")
    return valor
