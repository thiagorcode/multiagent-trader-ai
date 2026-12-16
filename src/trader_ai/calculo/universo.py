"""Universo de ativos: setor da matriz, small cap, liquidez (ADTV) e tempo de listagem.

Função pura: recebe os dados já lidos do banco e a config, devolve um `AtivoUniverso` por ticker.
Cada classe é um ativo separado (PETR3 e PETR4 entram os dois, com o mesmo CNPJ e setor).

- small cap = ticker na carteira do SMLL (config: definicao_small_cap); quem está no IBOV e no
  SMLL é small cap e usa o mínimo de liquidez de small cap.
- ADTV = soma do volume financeiro do ticker nos últimos `janela_dias` pregões do mercado,
  dividida pelo número de pregões. Dia sem negócio conta como zero: média só dos dias com
  negócio inflaria a liquidez de quem negocia pouco.
- listagem: `listado_desde` + `historico_minimo_listagem_anos` <= data_base.
- setor sem mapeamento não exclui: o ativo fica com setor None e o motivo.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from trader_ai.config import CadastroAtivos
from trader_ai.config.carteira import Universo
from trader_ai.interfaces import AtivoUniverso, CodigoNegociacao, EmpresaCadastro, IndiceB3

PREFIXO_HOLDING = "Emp. Adm. Part. - "
CENTAVO = Decimal("0.01")


@dataclass(frozen=True)
class DadosTicker:
    ticker: str
    indices: frozenset[str]  # índices em que o ticker está na data de referência
    listado_desde: date | None
    volumes: Sequence[Decimal | None]  # volume nos pregões da janela em que houve negócio


def montar_universo(
    tickers: Sequence[DadosTicker],
    *,
    codigos: Mapping[str, CodigoNegociacao],
    empresas: Mapping[str, EmpresaCadastro],
    pregoes_janela: int,
    data_base: date,
    data_referencia: date,
    universo: Universo,
    cadastro: CadastroAtivos,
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
        small = IndiceB3.SMLL.value in t.indices

        motivos = []
        adtv = None
        if t.volumes:
            soma = sum((v or Decimal(0) for v in t.volumes), Decimal(0))
            adtv = (soma / pregoes_janela).quantize(CENTAVO)
            limites = universo.liquidez.adtv_minimo_brl
            limite = Decimal(str(limites.small_cap if small else limites.large_mid))
            if adtv < limite:
                motivos.append(f"liquidez: ADTV R$ {adtv:,.0f} < R$ {limite:,.0f}")
        else:
            motivos.append(f"sem preço nos últimos {pregoes_janela} pregões")
        if t.listado_desde is None:
            motivos.append("listagem: sem data de início")
        elif t.listado_desde > minimo:
            anos = universo.historico_minimo_listagem_anos
            motivos.append(f"listagem: desde {t.listado_desde} (< {anos} anos)")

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
                listado_desde=t.listado_desde,
                motivo_exclusao="; ".join(motivos) or None,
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
