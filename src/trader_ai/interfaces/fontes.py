"""Portas de entrada de dados. Cada fonte concreta (BCB, B3, CVM, FRED) é um adaptador em
`coletor` que satisfaz um destes Protocols. O núcleo só conhece as portas.

Protocol = tipagem estrutural (como `interface` em TypeScript): o adaptador não precisa
herdar daqui; basta ter os métodos com as mesmas assinaturas. O mypy confere.
"""

from collections.abc import Sequence
from datetime import date
from typing import Protocol

from trader_ai.interfaces.dados import (
    CodigoNegociacao,
    ComposicaoCapital,
    Cotacao,
    EmpresaCadastro,
    ExpectativaAnual,
    IndicadorFocus,
    IndicadorMacro,
    IndicadorPrudencial,
    IndiceB3,
    LinhaDemonstrativo,
    ParticipacaoIndice,
    PontoBenchmark,
    PontoMacro,
    Provento,
)


class ErroFonte(Exception):
    """A fonte falhou de forma que novas tentativas não resolvem (ex.: resposta inválida)."""


class FonteIndisponivel(ErroFonte):
    """A fonte continuou falhando (rede, timeout, 5xx) depois de todas as novas tentativas."""


class IndicadorNaoSuportado(ErroFonte):
    """A fonte não publica o indicador pedido (ex.: pedir FED_FUNDS ao Banco Central)."""


class FonteMacro(Protocol):
    def suporta(self) -> frozenset[IndicadorMacro]:
        """Indicadores que esta fonte sabe buscar."""
        ...

    def serie(self, indicador: IndicadorMacro, inicio: date, fim: date) -> Sequence[PontoMacro]:
        """Pontos do indicador entre `inicio` e `fim` (inclusive), em ordem de data."""
        ...


class FonteExpectativas(Protocol):
    def expectativas_anuais(
        self, indicador: IndicadorFocus, inicio: date, fim: date
    ) -> Sequence[ExpectativaAnual]:
        """Medianas das pesquisas feitas entre `inicio` e `fim` (inclusive), todos os anos de
        referência, em ordem de data."""
        ...


class FonteIndices(Protocol):
    def composicao(self, indice: IndiceB3) -> Sequence[ParticipacaoIndice]:
        """Carteira teórica vigente do índice (a fonte só publica a do dia)."""
        ...


class FonteBenchmarks(Protocol):
    def fechamentos(self, indice: IndiceB3, inicio: date, fim: date) -> Sequence[PontoBenchmark]:
        """Fechamento diário do índice entre `inicio` e `fim` (inclusive), em ordem de data."""
        ...


class FontePrecos(Protocol):
    def cotacoes(self, inicio: date, fim: date) -> Sequence[Cotacao]:
        """Cotações diárias de todos os ativos no período."""
        ...


class FonteProventos(Protocol):
    def proventos(self, ticker: str, inicio: date, fim: date) -> Sequence[Provento]:
        """Proventos e eventos societários do ativo com data-com no período."""
        ...


class FonteCadastro(Protocol):
    def empresas(self) -> Sequence[EmpresaCadastro]:
        """Companhias abertas não canceladas, uma por CNPJ."""
        ...


class FonteCodigosNegociacao(Protocol):
    def codigos(self) -> Sequence[CodigoNegociacao]:
        """Códigos de ações e units negociados em bolsa, um por ticker."""
        ...


class FontePrudencial(Protocol):
    def indicadores(self, fim_trimestre: date) -> Sequence[IndicadorPrudencial]:
        """Métricas prudenciais de todos os conglomerados no trimestre. Vazio = não publicado."""
        ...


class FonteBalancos(Protocol):
    def demonstrativos(self, ano: int, trimestral: bool) -> Sequence[LinhaDemonstrativo]:
        """Demonstrativos do ano: DFP (anual) ou ITR (trimestral)."""
        ...

    def composicao_capital(self, ano: int, trimestral: bool) -> Sequence[ComposicaoCapital]:
        """Ações (capital integralizado e tesouraria) de cada documento do ano, DFP ou ITR."""
        ...
