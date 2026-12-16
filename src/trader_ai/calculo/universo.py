"""Universo de ativos: setor da matriz, small cap, liquidez (ADTV) e tempo de listagem.

Função pura: recebe os dados já lidos do banco e a config, devolve um `AtivoUniverso` por ticker.
Cada classe é um ativo separado (PETR3 e PETR4 entram os dois, com o mesmo CNPJ e setor).

- small cap = ticker na carteira do SMLL (config: definicao_small_cap); quem está no IBOV e no
  SMLL é small cap e usa o mínimo de liquidez de small cap.
- ADTV = soma do volume financeiro do ticker nos últimos `janela_dias` pregões do mercado,
  dividida pelo número de pregões. Dia sem negócio conta como zero: média só dos dias com
  negócio inflaria a liquidez de quem negocia pouco. O volume é só do mercado à vista em lote
  padrão (COTAHIST: TPMERC 010; o fracionário, código com "F", fica fora): estimativa
  conservadora, um pouco abaixo do volume total negociado.
- troca de código: se o ticker começou a negociar dentro da janela e a listagem (FCA/override)
  é anterior, os pregões com o código antigo contam como zero e o ADTV sai subestimado. Não
  exclui por isso: vira `alerta` e, se a liquidez reprovar, o motivo leva a observação.
- listagem: início + `historico_minimo_listagem_anos` <= data_base. Início (listagem="fca"):
  override de CNPJ no config > Data_Inicio_Listagem do FCA > 1º pregão em precos_diarios. Com
  override de CNPJ o FCA não é consultado (o código dele no FCA é lixo): sem data no override,
  vale o 1º pregão. listagem="precos": só o 1º pregão.
  shortcut: precos_diarios só cobre ~5 anos; basta para o mínimo de 3 anos da config.
- composição: todos os índices da base precisam ter carteira, com datas próximas (ver
  `data_da_composicao`).
- setor sem mapeamento não exclui: o ativo fica com setor None e o motivo.
- ticker com `indices` vazio (saiu de IBOV/SMLL, mas está na tabela `ativos`) é regravado como
  excluído "fora de IBOV/SMLL em <data>", com a data de referência nova.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal
from typing import Literal

from trader_ai.config import CadastroAtivos
from trader_ai.config.carteira import Universo
from trader_ai.interfaces import AtivoUniverso, CodigoNegociacao, EmpresaCadastro, IndiceB3

PREFIXO_HOLDING = "Emp. Adm. Part. - "
CENTAVO = Decimal("0.01")
# Carteiras dos índices coletadas em dias muito diferentes misturariam fotos (ex.: SMLL antigo
# depois de um rebalanceamento); 7 dias cobre um feriado prolongado sem coleta.
DIVERGENCIA_MAX_COMPOSICAO = timedelta(days=7)

type Listagem = Literal["fca", "precos"]


def data_da_composicao(datas: Mapping[str, date], base: Sequence[str]) -> date:
    """Data de referência do universo: a mais recente entre as carteiras dos índices da base.
    ValueError se faltar índice ou se as datas divergirem mais que DIVERGENCIA_MAX_COMPOSICAO."""
    if faltam := [i for i in base if i not in datas]:
        raise ValueError(f"sem composição de {faltam}: rode coletar-indices")
    usadas = [datas[i] for i in base]
    if max(usadas) - min(usadas) > DIVERGENCIA_MAX_COMPOSICAO:
        detalhe = ", ".join(f"{i} {datas[i]}" for i in base)
        raise ValueError(f"composições em datas distantes ({detalhe}): rode coletar-indices")
    return max(usadas)


@dataclass(frozen=True)
class DadosTicker:
    ticker: str
    indices: frozenset[str]  # índices em que o ticker está na data de referência
    primeiro_pregao: date | None  # 1ª data do ticker em precos_diarios
    volumes: Sequence[Decimal | None]  # volume nos pregões da janela em que houve negócio


def montar_universo(
    tickers: Sequence[DadosTicker],
    *,
    codigos: Mapping[str, CodigoNegociacao],
    empresas: Mapping[str, EmpresaCadastro],
    pregoes_janela: int,
    inicio_janela: date,  # pregão mais antigo da janela de liquidez
    data_base: date,
    data_referencia: date,
    universo: Universo,
    cadastro: CadastroAtivos,
    listagem: Listagem,
    fonte: str,
) -> list[AtivoUniverso]:
    if pregoes_janela < 1:
        raise ValueError("janela sem pregões: não há preços no banco")
    ano_minimo = data_base.year - universo.historico_minimo_listagem_anos
    try:
        minimo = data_base.replace(year=ano_minimo)
    except ValueError:  # 29/02 num ano não bissexto
        minimo = date(ano_minimo, 2, 28)
    ativos = []
    for t in tickers:
        ligacao = cadastro.cnpj_por_ticker.get(t.ticker)
        codigo = codigos.get(t.ticker)
        cnpj = ligacao.cnpj if ligacao else codigo.cnpj if codigo else None
        empresa = empresas.get(cnpj) if cnpj else None
        setor, motivo_setor = _setor(t.ticker, cnpj, empresa, cadastro)
        if listagem == "precos":
            desde = t.primeiro_pregao
        elif ligacao:
            desde = ligacao.inicio_listagem or t.primeiro_pregao
        else:
            desde = (codigo.inicio_listagem if codigo else None) or t.primeiro_pregao
        small = IndiceB3.SMLL.value in t.indices
        troca = (
            "troca de código na janela: ADTV subestimado"
            if t.primeiro_pregao
            and desde
            and t.primeiro_pregao > inicio_janela
            and desde < t.primeiro_pregao
            else None
        )

        motivos = []
        adtv = None
        if t.volumes:
            soma = sum((v or Decimal(0) for v in t.volumes), Decimal(0))
            adtv = (soma / pregoes_janela).quantize(CENTAVO)
            limites = universo.liquidez.adtv_minimo_brl
            limite = Decimal(str(limites.small_cap if small else limites.large_mid))
            if adtv < limite:
                obs = f" ({troca})" if troca else ""
                motivos.append(f"liquidez: ADTV R$ {adtv:,.0f} < R$ {limite:,.0f}{obs}")
        else:
            motivos.append(f"sem preço nos últimos {pregoes_janela} pregões")
        if desde is None:
            motivos.append("listagem: sem data de início")
        elif desde > minimo:
            anos = universo.historico_minimo_listagem_anos
            motivos.append(f"listagem: desde {desde} (< {anos} anos)")
        if not t.indices:  # fora do universo: os outros motivos não interessam mais
            motivos = [f"fora de {'/'.join(universo.base)} em {data_referencia}"]

        ativos.append(
            AtivoUniverso(
                ticker=t.ticker,
                data_referencia=data_referencia,
                cnpj=cnpj,
                nome=empresa.nome if empresa else codigo.nome if codigo else None,
                setor_cvm=empresa.setor if empresa else None,
                setor=setor,
                motivo_sem_setor=motivo_setor,
                is_small_cap=small,
                liquidez_media=adtv,
                listado_desde=desde,
                motivo_exclusao="; ".join(motivos) or None,
                alerta=troca,
                fonte=fonte,
            )
        )
    return ativos


def _setor(
    ticker: str, cnpj: str | None, empresa: EmpresaCadastro | None, cadastro: CadastroAtivos
) -> tuple[str | None, str | None]:
    """(setor da matriz, None) ou (None, motivo)."""
    if (manual := cadastro.setor_por_ticker.get(ticker)) is not None:
        return (manual, None) if isinstance(manual, str) else (None, manual.motivo)
    if cnpj is None:
        return None, "sem CNPJ: ticker sem código válido no FCA"
    if empresa is None:
        return None, f"CNPJ {cnpj} fora do cadastro da CVM"
    setor = cadastro.setor_cvm.get(empresa.setor) or cadastro.setor_cvm.get(
        empresa.setor.removeprefix(PREFIXO_HOLDING)
    )
    if setor is None:
        return None, f"setor CVM sem mapeamento: {empresa.setor}"
    return setor, None
