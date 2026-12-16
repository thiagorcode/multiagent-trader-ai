"""Cadastro dos ativos (config/cadastro_ativos.yaml): setor CVM -> matriz e correções por ticker."""

from collections.abc import Collection
from datetime import date
from typing import Annotated

from pydantic import Field

from trader_ai.config.base import Modelo

Cnpj = Annotated[str, Field(pattern=r"^\d{2}\.\d{3}\.\d{3}/\d{4}-\d{2}$")]  # como empresas_cvm
Ticker = Annotated[str, Field(pattern=r"^[A-Z][A-Z0-9]{3}\d{1,2}$")]


class LigacaoTicker(Modelo):
    cnpj: Cnpj
    evidencia: Annotated[str, Field(min_length=1)]  # de onde veio a ligação
    inicio_listagem: date | None = None  # Data_Inicio_Listagem da linha do FCA com código errado


class SemSetor(Modelo):
    """Ticker forçado a ficar sem setor da matriz (o setor CVM levaria a um setor errado)."""

    setor: None
    motivo: Annotated[str, Field(min_length=1)]


class CadastroAtivos(Modelo):
    versao: int
    setor_cvm: dict[str, str]  # SETOR_ATIV da CVM -> setor da matriz
    # vence o setor_cvm (empresas de setor CVM ambíguo); SemSetor = sem setor, com motivo
    setor_por_ticker: dict[Ticker, str | SemSetor]
    cnpj_por_ticker: dict[Ticker, LigacaoTicker]  # vence o FCA (código errado no formulário)

    def destinos_fora_da_matriz(self, setores_matriz: Collection[str]) -> list[str]:
        por_ticker = (s for s in self.setor_por_ticker.values() if isinstance(s, str))
        destinos = {*self.setor_cvm.values(), *por_ticker}
        return sorted(destinos - set(setores_matriz))
