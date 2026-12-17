"""Nota calculada do agente Fundamentalista: indicadores -> faixas da régua -> nota 1-10, sem IA.

Por subcritério (auditável): valores do indicador, faixa que casou, nota e peso. Situações:
- calculada: o indicador caiu numa faixa;
- sem_dado: indicador None, por falta de dado ou base sem sentido (lucro somado <= 0, EBITDA <= 0);
  nunca vira 5 neutro. Caixa líquido com EBITDA <= 0 também cai aqui (a razão não existe), não
  em "caixa líquido": sem EBITDA não há como medir a dívida contra a geração;
- veto: caiu numa faixa "VETO" (o filtro de vetos tira o ativo; ver `calculo.vetos`);
- a_interpretar: subcritério só com âncoras (ex.: capital "folga confortável"): fica para a IA,
  que recebe os valores; não entra na nota calculada;
- sem_regua: sem faixas e sem âncoras na rubrica (seguradoras.rentabilidade): conta como sem dado.

Nota do grupo = média ponderada das calculadas, renormalizada pelo peso que tem nota. Se esse peso
for menor que `fracao_minima_com_dado` do peso dos subcritérios com régua (tudo menos
a_interpretar), a nota é None com alerta.

Subcritério com mais de um indicador (crescimento: receita e lucro) = média das notas dos que têm
dado. REVISAR: convenção provisória, a rubrica não diz como combinar.

`nota_subcriterio` e `agregar` são as mesmas do Valuation (`calculo.valuation`).
"""

from collections.abc import Callable, Collection, Mapping, Sequence
from dataclasses import dataclass, field, replace
from decimal import Decimal
from enum import StrEnum

from trader_ai.calculo.contas import Fundamentos, GrupoRubrica
from trader_ai.calculo.indicadores import (
    cagr_real,
    desvio_padrao,
    divida_liquida_ebitda,
    ebitda_negativo_com_divida,
    eficiencia_bancaria,
    fco_sobre_lucro,
    indice_combinado,
    margem_ebit,
    media,
    roe,
    roic,
)
from trader_ai.calculo.reguas import faixa_do_valor, interpretar_faixas
from trader_ai.config.rubricas import Faixas, RubricaFundamentalista, Subcriterio
from trader_ai.interfaces import MetricaPrudencial

ANOS_MEDIA = 3  # "ROIC/ROE médio 3 anos", "soma de 3 anos" (rubrica)
ANOS_CRESCIMENTO = 5  # "CAGR real ... 5 anos (6 DFPs)"
ANOS_ESTABILIDADE = 5  # "desvio-padrão 5 anos"


class Situacao(StrEnum):
    CALCULADA = "calculada"
    SEM_DADO = "sem_dado"
    VETO = "veto"
    A_INTERPRETAR = "a_interpretar"
    SEM_REGUA = "sem_regua"


@dataclass(frozen=True, slots=True)
class NotaSubcriterio:
    nome: str
    peso: Decimal
    metrica: str | None
    valores: dict[str, Decimal | None]  # indicador -> valor (fração ou múltiplo)
    situacao: Situacao
    faixas: dict[str, str] = field(default_factory=dict)  # indicador -> rótulo da faixa
    nota: Decimal | None = None
    motivo: str | None = None


@dataclass(frozen=True, slots=True)
class NotaCalculada:
    grupo: GrupoRubrica
    subcriterios: tuple[NotaSubcriterio, ...]
    nota: Decimal | None
    fracao_com_dado: Decimal  # peso com nota / peso dos subcritérios com régua
    alertas: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class EntradaFundamentalista:
    """`serie`: DFPs anuais em ordem cronológica; `anos`: o ano de cada um (mesmo tamanho,
    consecutivos, senão ValueError: um ano faltando no meio faria a média de 3 anos ou o CAGR de 5
    cobrirem outro período sem aviso). `ano_esperado`: ano do DFP mais recente que já devia
    existir; se o último for outro, alerta (dado velho, ex.: DM Financeira com 2024 em dez/2026).
    `ipca_acumulado`: IPCA no período do CAGR (fração), None = sem dado.
    `prudencial`: último trimestre publicado do conglomerado (bancos); `prudencial_antes`:
    métricas que o conglomerado já publicou em trimestres anteriores."""

    serie: Sequence[Fundamentos]
    anos: Sequence[int]
    ano_esperado: int | None = None
    ipca_acumulado: Decimal | None = None
    prudencial: Mapping[MetricaPrudencial, Decimal] = field(default_factory=dict)
    prudencial_antes: Collection[MetricaPrudencial] = ()

    def __post_init__(self) -> None:
        checar_anos(self.serie, self.anos)

    def alertas(self) -> list[str]:
        ultimo = self.anos[-1] if self.anos else None
        if self.ano_esperado is None or ultimo == self.ano_esperado:
            return []
        return [f"último DFP é de {ultimo or 'nenhum ano'}, esperado {self.ano_esperado}"]


def checar_anos(serie: Sequence[Fundamentos], anos: Sequence[int]) -> None:
    """ValueError se `anos` não tiver o tamanho da série ou não for consecutivo e crescente."""
    if len(anos) != len(serie):
        raise ValueError(f"{len(serie)} DFPs para {len(anos)} anos")
    esperado = list(range(anos[0], anos[0] + len(anos))) if anos else []
    if list(anos) != esperado:
        raise ValueError(f"DFPs fora de ordem ou com ano faltando: {list(anos)}")


Valores = Callable[[EntradaFundamentalista], dict[str, Decimal | None]]


def _ultimo(indicador: Callable[[Fundamentos], Decimal | None]) -> Valores:
    return lambda e: {indicador.__name__: indicador(e.serie[-1]) if e.serie else None}


def _crescimento(e: EntradaFundamentalista) -> dict[str, Decimal | None]:
    def cagr(conta: Callable[[Fundamentos], Decimal]) -> Decimal | None:
        if e.ipca_acumulado is None:
            return None
        return cagr_real(e.serie, conta, ANOS_CRESCIMENTO, e.ipca_acumulado)

    return {
        "cagr_real_receita": cagr(lambda f: f.receita),
        "cagr_real_lucro": cagr(lambda f: f.lucro),
    }


def _inadimplencia(p: Mapping[MetricaPrudencial, Decimal]) -> Decimal | None:
    inadimplida = p.get(MetricaPrudencial.CARTEIRA_INADIMPLIDA)
    carteira = p.get(MetricaPrudencial.CARTEIRA_CREDITO)
    return None if inadimplida is None or not carteira else inadimplida / carteira


# (grupo, subcritério da rubrica) -> indicadores. Subcritério novo na rubrica sem linha aqui = erro.
INDICADORES: dict[tuple[GrupoRubrica, str], Valores] = {
    (GrupoRubrica.NAO_FINANCEIRA, "rentabilidade"): lambda e: {
        "roic_medio_3a": media(e.serie, roic, ANOS_MEDIA)
    },
    # shortcut: dívida/EBITDA e eficiência pelo último DFP, não pelos últimos 12 meses (LTM);
    # trocar por LTM quando a série tiver os ITRs dos 4 últimos trimestres.
    (GrupoRubrica.NAO_FINANCEIRA, "endividamento"): _ultimo(divida_liquida_ebitda),
    (GrupoRubrica.NAO_FINANCEIRA, "margens"): lambda e: {
        "margem_ebit": margem_ebit(e.serie[-1]) if e.serie else None,
        "desvio_padrao_margem_ebit_5a": desvio_padrao(e.serie, margem_ebit, ANOS_ESTABILIDADE),
    },
    (GrupoRubrica.NAO_FINANCEIRA, "crescimento"): _crescimento,
    (GrupoRubrica.NAO_FINANCEIRA, "geracao_caixa"): lambda e: {
        "fco_sobre_lucro_3a": fco_sobre_lucro(e.serie, ANOS_MEDIA)
    },
    (GrupoRubrica.BANCO, "rentabilidade"): lambda e: {
        "roe_medio_3a": media(e.serie, roe, ANOS_MEDIA)
    },
    (GrupoRubrica.BANCO, "capital"): lambda e: {
        "indice_basileia": e.prudencial.get(MetricaPrudencial.INDICE_BASILEIA),
        "indice_capital_principal": e.prudencial.get(MetricaPrudencial.INDICE_CAPITAL_PRINCIPAL),
    },
    (GrupoRubrica.BANCO, "inadimplencia"): lambda e: {
        "inadimplida_sobre_carteira": _inadimplencia(e.prudencial)
    },
    (GrupoRubrica.BANCO, "eficiencia"): _ultimo(eficiencia_bancaria),  # shortcut: idem (LTM)
    (GrupoRubrica.SEGURADORA, "rentabilidade"): lambda e: {
        "roe_medio_3a": media(e.serie, roe, ANOS_MEDIA)
    },
    (GrupoRubrica.SEGURADORA, "subscricao"): _ultimo(indice_combinado),
}


def nota_subcriterio(
    nome: str, sub: Subcriterio, valores: dict[str, Decimal | None], faixas: Faixas | None = None
) -> NotaSubcriterio:
    """Aplica a régua (`faixas`, padrão `sub.faixas`) a cada valor e tira a média das notas."""
    faixas = sub.faixas if faixas is None else faixas
    n = NotaSubcriterio(nome, Decimal(str(sub.peso)), sub.metrica, valores, Situacao.SEM_DADO)
    if not faixas:
        if sub.ancoras:
            return replace(n, situacao=Situacao.A_INTERPRETAR)
        return replace(n, situacao=Situacao.SEM_REGUA, motivo="rubrica sem faixas nem âncoras")
    regua = interpretar_faixas(faixas)
    casadas = {k: faixa_do_valor(regua, v) for k, v in valores.items() if v is not None}
    n = replace(n, faixas={k: f.rotulo for k, f in casadas.items()})
    vetos = [f"{k} {f.rotulo}" for k, f in casadas.items() if f.nota is None]
    if vetos:
        return replace(n, situacao=Situacao.VETO, motivo=f"faixa VETO: {', '.join(vetos)}")
    faltam = [k for k, v in valores.items() if v is None]
    if faltam:
        n = replace(n, motivo=f"sem valor (dado ausente ou base <= 0): {', '.join(faltam)}")
    notas = [Decimal(f.nota) for f in casadas.values() if f.nota is not None]
    if not notas:
        return n
    return replace(n, situacao=Situacao.CALCULADA, nota=sum(notas, Decimal(0)) / len(notas))


def _alertas_prudenciais(e: EntradaFundamentalista) -> list[str]:
    alertas = [
        f"{m.value}: o conglomerado publicava e não publicou no último trimestre"
        for m in MetricaPrudencial
        if m in e.prudencial_antes and m not in e.prudencial
    ]
    if not e.prudencial and not e.prudencial_antes:
        alertas.append("banco sem dados prudenciais (IF.data): capital e inadimplência sem valor")
    return alertas


def nota_fundamentalista(
    rubrica: RubricaFundamentalista, grupo: GrupoRubrica, entrada: EntradaFundamentalista
) -> NotaCalculada:
    """Aplica a régua do `grupo` (de `contas.grupo_rubrica`) aos indicadores da entrada."""
    grupo_rubrica = getattr(rubrica, grupo.value)
    subs = []
    for nome, sub in grupo_rubrica.subcriterios.items():
        indicador = INDICADORES.get((grupo, nome))
        if indicador is None:
            raise ValueError(f"subcritério {grupo.value}.{nome} da rubrica sem indicador no código")
        s = nota_subcriterio(nome, sub, indicador(entrada))
        if (
            nome == "endividamento"
            and entrada.serie
            and ebitda_negativo_com_divida(entrada.serie[-1])
        ):
            s = replace(s, situacao=Situacao.VETO, motivo="EBITDA <= 0 com dívida líquida > 0")
        subs.append(s)

    alertas = entrada.alertas()
    if grupo is GrupoRubrica.BANCO:
        alertas += _alertas_prudenciais(entrada)
    alertas += [
        f"{s.nome} sem régua: aguardando decisão do usuário"
        for s in subs
        if s.situacao is Situacao.SEM_REGUA
    ]
    nota, fracao, sem_nota = agregar(subs, rubrica.fracao_minima_com_dado)
    return NotaCalculada(grupo, tuple(subs), nota, fracao, tuple(alertas + sem_nota))


def agregar(
    subs: Sequence[NotaSubcriterio], fracao_minima: float
) -> tuple[Decimal | None, Decimal, list[str]]:
    """Média ponderada das notas, renormalizada pelo peso com nota -> (nota, fração com dado,
    alertas). Abaixo de `fracao_minima` do peso com régua, a nota é None com alerta."""
    alertas: list[str] = []
    com_regua = [s for s in subs if s.situacao is not Situacao.A_INTERPRETAR]
    # shortcut: subcritério em VETO fica fora da média (conta como sem nota): o ativo já sai pelo
    # veto; dar nota a ele quando o dashboard mostrar a nota de ativos vetados.
    com_nota = [s for s in com_regua if s.nota is not None]
    peso_regua = sum((s.peso for s in com_regua), Decimal(0))
    peso_nota = sum((s.peso for s in com_nota), Decimal(0))
    fracao = peso_nota / peso_regua if peso_regua else Decimal(0)
    nota = None
    if com_nota and fracao >= Decimal(str(fracao_minima)):
        nota = sum((s.peso * s.nota for s in com_nota if s.nota is not None), Decimal(0))
        nota /= peso_nota
    else:
        faltam = [s.nome for s in com_regua if s.nota is None]
        alertas.append(
            f"nota calculada sem valor: só {fracao:.0%} do peso com dado "
            f"(mínimo {fracao_minima:.0%}); faltam {', '.join(faltam)}"
        )
    return nota, fracao, alertas
