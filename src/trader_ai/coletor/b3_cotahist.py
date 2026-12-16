"""Adaptador do arquivo de séries históricas da B3 (COTAHIST) para a porta FontePrecos.

Arquivos: https://bvmf.bmfbovespa.com.br/InstDados/SerHist/COTAHIST_A{ano}.ZIP (ano, até ~90 MB)
e COTAHIST_D{ddmmaaaa}.ZIP (um dia, ~500 KB), um .TXT dentro, mesmo layout. Período curto (job
diário) usa os diários; o diário de dia sem pregão (fim de semana, feriado, ainda não publicado)
responde 404 e vira "sem dado". Visto em dez/2026: os diários de dez/2025 ainda estão no ar.
Trecho que chega a 31/12 (fechamento do ano, inclusive na virada) vai sempre pelo anual: um
diário em 404 ali faria o ano ser dado como completo sem o pregão.
Formato de largura fixa (layout publicado pela B3; conferido em dez/2026):
- registro 00 = cabeçalho, 01 = cotação, 99 = trailer com o total de registros (pos. 32-42):
  só os 01 (2025 em diante e diários) ou 01 + cabeçalho e trailer (anuais até 2024);
- preços com 2 casas implícitas (inteiro "0000000003979" = 39,79), por lote de FATCOT ações:
  preço unitário = preço / FATCOT (há papéis cotados por lote de 100 ou 1000);
- VOLTOT = volume financeiro do dia em R$, também com 2 casas implícitas.
Filtro: mercado à vista (TPMERC 010), CODBDI 02 (lote padrão), 07 e 08 (recuperação
extrajudicial/judicial: continuam sendo ações e a performance precisa do preço delas) e ESPECI de
ação (ON, PN*, UNT). Ficam fora BDR, FII, ETF, fracionário, opções, termo.
"""

import io
import zipfile
import zlib
from collections.abc import Iterable, Sequence
from datetime import date, datetime, timedelta
from decimal import Decimal

from trader_ai.coletor.http import ClienteHttp
from trader_ai.interfaces import Cotacao, ErroFonte

URL = "https://bvmf.bmfbovespa.com.br/InstDados/SerHist/COTAHIST_A{ano}.ZIP"
URL_DIA = "https://bvmf.bmfbovespa.com.br/InstDados/SerHist/COTAHIST_D{dia:%d%m%Y}.ZIP"
# Trechos de até 15 dias vão pelos diários (o job diário pede ~8: último pregão - 7 dias).
DIAS_MAX_DIARIO = 15
# Janela sem nenhum diário e com tantos dias úteis em 404 (fora o último, que pode ainda não ter
# saído) não é feriado: é URL mudada ou fonte fora. Dias úteis seguidos sem pregão: até 2
# (Carnaval; 24 e 25/12).
MAX_DIAS_UTEIS_SEM_ARQUIVO = 3
CODBDI_ACOES = frozenset({"02", "07", "08"})
# ESPECI de ações: ON, PN (PNA, PNB...) e UNT (units). Necessário além do CODBDI: até 2022 os BDRs
# (ESPECI DRN, DRE, DR1...) vinham com CODBDI 02, como as ações; o IBOV11 (ESPECI IBO) também.
ESPECI_ACOES = ("ON", "PN", "UNT")
TPMERC_A_VISTA = "010"


class FonteB3Cotahist:
    """Satisfaz FontePrecos (Protocol) sem herdar dela."""

    def __init__(self, http: ClienteHttp) -> None:
        self._http = http

    def cotacoes(self, inicio: date, fim: date) -> Sequence[Cotacao]:
        cotacoes: list[Cotacao] = []
        for ano in range(inicio.year, fim.year + 1):
            ini, fi = max(inicio, date(ano, 1, 1)), min(fim, date(ano, 12, 31))
            if (fi - ini).days < DIAS_MAX_DIARIO and fi < date(ano, 12, 31):
                cotacoes.extend(self._dias(ini, fi))
                continue
            conteudo = self._http.get_bytes(URL.format(ano=ano))
            cotacoes.extend(c for c in _ler_zip(str(ano), conteudo) if ini <= c.data <= fi)
        return cotacoes

    def _dias(self, inicio: date, fim: date) -> list[Cotacao]:
        cotacoes: list[Cotacao] = []
        achados = sem_arquivo = 0
        dia = inicio
        while dia <= fim:
            if dia.weekday() < 5:  # sábado e domingo nunca têm pregão: nem pergunta
                conteudo = self._http.get_bytes_ou_nada(URL_DIA.format(dia=dia))
                if conteudo is None:
                    sem_arquivo += dia < fim
                else:
                    achados += 1
                    do_dia = _ler_zip(f"{dia:%d/%m/%Y}", conteudo)
                    if any(c.data != dia for c in do_dia):
                        raise ErroFonte(f"COTAHIST_D {dia:%d/%m/%Y}: cotação de outro dia")
                    cotacoes.extend(do_dia)
            dia += timedelta(days=1)
        if not achados and sem_arquivo >= MAX_DIAS_UTEIS_SEM_ARQUIVO:
            raise ErroFonte(
                f"COTAHIST_D: nenhum arquivo de {inicio} a {fim} ({sem_arquivo} dias úteis em 404)"
            )
        return cotacoes


def _ler_zip(nome_arquivo: str, conteudo: bytes) -> list[Cotacao]:
    """Lê o .TXT de dentro do ZIP linha a linha: o texto de um ano tem ~600 MB e não cabe
    confortavelmente na memória de uma vez (medido: 2,3 GB de pico lendo tudo)."""
    try:
        with zipfile.ZipFile(io.BytesIO(conteudo)) as z:
            (nome,) = z.namelist()  # o ZIP da B3 traz um único .TXT
            with z.open(nome) as bruto:
                return ler_cotahist(io.TextIOWrapper(bruto, encoding="latin-1"))
    # zlib.error: dado comprimido corrompido; EOFError: fluxo truncado. Nenhum é ValueError.
    except (zipfile.BadZipFile, zlib.error, EOFError, ValueError) as e:
        raise ErroFonte(f"COTAHIST {nome_arquivo}: ZIP inválido ({e})") from e


def ler_cotahist(linhas: Iterable[str]) -> list[Cotacao]:
    """Lê as linhas de um COTAHIST e devolve as cotações de ações à vista.

    Falha alto se o arquivo estiver truncado (sem trailer ou com total diferente) ou se uma
    linha de ação estiver malformada: gravar metade de um ano em silêncio seria pior.
    """
    registros = 0
    cotacoes: list[Cotacao] = []
    primeira = ultima = ""
    for bruta in linhas:
        linha = bruta.rstrip("\r\n")
        if not primeira:
            primeira = linha
        ultima = linha
        if linha.startswith("01"):
            registros += 1
            cotacao = _acao(linha)
            if cotacao:
                cotacoes.append(cotacao)
    if not primeira.startswith("00COTAHIST"):
        raise ErroFonte("COTAHIST: cabeçalho 00COTAHIST ausente")
    if not ultima.startswith("99COTAHIST"):
        raise ErroFonte("COTAHIST: trailer 99 ausente (arquivo truncado?)")
    total = int(ultima[31:42])
    # A B3 não é consistente: os anuais até 2024 contam também cabeçalho e trailer (+2).
    if total not in (registros, registros + 2):
        raise ErroFonte(f"COTAHIST: {registros} registros, trailer diz {total}")
    return _sem_duplicatas(cotacoes)


def _acao(linha: str) -> Cotacao | None:
    # Posições do layout da B3 são 1-based e inclusivas; no Python, [ini-1:fim].
    if (
        linha[24:27] != TPMERC_A_VISTA
        or linha[10:12] not in CODBDI_ACOES
        or not linha[39:49].startswith(ESPECI_ACOES)
    ):
        return None
    try:
        fator = int(linha[210:217])
        return Cotacao(
            ticker=linha[12:24].strip(),
            data=datetime.strptime(linha[2:10], "%Y%m%d").date(),
            abertura=_preco(linha[56:69], fator),
            maxima=_preco(linha[69:82], fator),
            minima=_preco(linha[82:95], fator),
            fechamento=_preco(linha[108:121], fator),
            volume_financeiro=Decimal(int(linha[170:188])) / 100,
            fonte="b3_cotahist",
        )
    except (ValueError, ZeroDivisionError) as e:
        raise ErroFonte(f"COTAHIST: linha inválida {linha[:40]!r}…") from e


def _preco(campo: str, fator: int) -> Decimal:
    return Decimal(int(campo)) / 100 / fator  # divisores 100 e 10^n: resultado decimal exato


def _sem_duplicatas(cotacoes: list[Cotacao]) -> list[Cotacao]:
    """Mesmo ticker no mesmo dia: igual é descartado, diferente é erro (o upsert do Postgres
    recusa a mesma chave duas vezes no mesmo comando, e escolher uma esconderia o problema)."""
    por_chave: dict[tuple[str, date], Cotacao] = {}
    for c in cotacoes:
        anterior = por_chave.get((c.ticker, c.data))
        if anterior is not None and anterior != c:
            raise ErroFonte(f"COTAHIST: {c.ticker} {c.data} veio duas vezes com valores diferentes")
        por_chave[(c.ticker, c.data)] = c
    return list(por_chave.values())
