"""Vetos determinísticos (config `vetos` e `universo.liquidez`): tiram o ativo antes da IA.

Cada veto sai com regra e motivo. Dado faltando para decidir vira ALERTA, nunca "passou":
- dívida: dívida líquida/EBITDA > `divida_liquida_ebitda_max` (só não financeiras), EBITDA <= 0
  com dívida líquida > 0 (decisão do usuário) e qualquer faixa "VETO" da régua (a rubrica repete
  o limite: se as duas divergirem, o veto sai de qualquer uma, nunca some);
- prejuízo: mais de `max_anos_com_prejuizo` anos com lucro (controladores) < 0 nos últimos `anos`;
- dívida sem dado para decidir (sem DFP, EBITDA, dívida ou caixa) -> alerta;
- liquidez: ADTV abaixo do mínimo (small cap ou large/mid). O ADTV vem pronto (calculado na
  montagem do universo, `ativos.liquidez_media`); None -> alerta;
- eventos (recuperação judicial, ressalva da auditoria...): sem fonte ainda. Quem tiver o dado
  passa `eventos`; None = não verificado, com alerta.

Ficam para o criador (depois da IA): `nota_fundamentalista_min` e `nota_cenario_pessimista_min`.
"""

from collections.abc import Collection, Sequence
from dataclasses import dataclass
from decimal import Decimal

from trader_ai.calculo.contas import Fundamentos, GrupoRubrica
from trader_ai.calculo.fundamentalista import EntradaFundamentalista, NotaCalculada, Situacao
from trader_ai.calculo.indicadores import divida_liquida_ebitda, ebitda_negativo_com_divida
from trader_ai.config.carteira import Liquidez, Vetos


@dataclass(frozen=True, slots=True)
class Veto:
    regra: str
    motivo: str


@dataclass(frozen=True, slots=True)
class ResultadoVetos:
    vetos: tuple[Veto, ...]
    alertas: tuple[str, ...]


def vetos_deterministicos(
    regras: Vetos,
    liquidez: Liquidez,
    *,
    nota: NotaCalculada,
    entrada: EntradaFundamentalista,
    adtv_brl: Decimal | None,
    small_cap: bool | None,
    eventos: Collection[str] | None,
) -> ResultadoVetos:
    """`entrada`: a mesma da nota (série já validada: anos consecutivos)."""
    serie = entrada.serie
    vetos: list[Veto] = []
    alertas: list[str] = []

    if nota.grupo is GrupoRubrica.NAO_FINANCEIRA:
        motivo = _divida_nao_verificada(serie)
        if motivo:
            alertas.append(f"dívida/EBITDA não verificada: {motivo}")
    if nota.grupo is GrupoRubrica.NAO_FINANCEIRA and serie:
        dl = divida_liquida_ebitda(serie[-1])
        limite = Decimal(str(regras.divida_liquida_ebitda_max))
        if dl is not None and dl > limite:
            vetos.append(
                Veto("divida_liquida_ebitda_max", f"dívida líquida/EBITDA {dl:.2f} > {limite}")
            )
        if ebitda_negativo_com_divida(serie[-1]):
            vetos.append(Veto("ebitda_negativo_com_divida", "EBITDA <= 0 com dívida líquida > 0"))
    vetos += [
        Veto(f"regua.{s.nome}", s.motivo or "faixa VETO")
        for s in nota.subcriterios
        if s.situacao is Situacao.VETO
    ]

    prejuizo = regras.prejuizo_em_anos_recentes
    janela = serie[-prejuizo.anos :]
    perdas = sum(1 for f in janela if f.lucro < 0)
    if perdas > prejuizo.max_anos_com_prejuizo:
        vetos.append(
            Veto(
                "prejuizo_em_anos_recentes",
                f"{perdas} anos com prejuízo nos últimos {len(janela)} "
                f"(máximo {prejuizo.max_anos_com_prejuizo})",
            )
        )
    elif len(janela) < prejuizo.anos:
        alertas.append(f"prejuízo: só {len(janela)} de {prejuizo.anos} anos para verificar")

    if adtv_brl is None or small_cap is None:
        alertas.append("liquidez não verificada: sem ADTV ou sem saber se é small cap")
    else:
        minimo = (
            liquidez.adtv_minimo_brl.small_cap if small_cap else liquidez.adtv_minimo_brl.large_mid
        )
        if adtv_brl < Decimal(str(minimo)):
            tipo = "small cap" if small_cap else "large/mid"
            vetos.append(
                Veto("liquidez", f"ADTV R$ {adtv_brl:,.0f} < mínimo {tipo} R$ {minimo:,.0f}")
            )

    # shortcut: "eventos não verificados" sai por ativo (repete em todos); virar um alerta por
    # execução quando existir o chamador que monta a execução.
    if eventos is None:
        alertas.append(
            f"eventos não verificados (sem fonte): {', '.join(regras.eventos_desqualificantes)}"
        )
    else:
        desconhecidos = set(eventos) - set(regras.eventos_desqualificantes)
        if desconhecidos:
            raise ValueError(f"eventos fora do config: {sorted(desconhecidos)}")
        vetos += [Veto(f"evento.{e}", e) for e in eventos]

    return ResultadoVetos(tuple(vetos), tuple(alertas))


def _divida_nao_verificada(serie: Sequence[Fundamentos]) -> str | None:
    """Por que o veto de dívida não pôde ser decidido; None se foi (ou se não se aplica).
    EBITDA <= 0 com dívida vira veto; com caixa líquido fica sem veto (a razão não existe, mas
    a empresa não deve): ver `calculo.fundamentalista`."""
    if not serie:
        return "sem DFP"
    f = serie[-1]
    if f.ebitda is None:
        return "EBITDA sem dado"
    if f.divida_bruta is None or f.caixa is None:
        return "dívida bruta ou caixa sem dado"
    return None
