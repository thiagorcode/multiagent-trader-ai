"""Cadastro dos ativos (config/cadastro_ativos.yaml): setor CVM -> matriz e correções por ticker."""

from collections.abc import Collection
from typing import Annotated

from pydantic import Field

from trader_ai.config.base import Modelo

Cnpj = Annotated[str, Field(pattern=r"^\d{2}\.\d{3}\.\d{3}/\d{4}-\d{2}$")]  # como empresas_cvm
Ticker = Annotated[str, Field(pattern=r"^[A-Z][A-Z0-9]{3}\d{1,2}$")]


class LigacaoTicker(Modelo):
    cnpj: Cnpj
    evidencia: Annotated[str, Field(min_length=1)]  # de onde veio a ligação


class CadastroAtivos(Modelo):
    versao: int
    setor_cvm: dict[str, str]  # SETOR_ATIV da CVM -> setor da matriz
    setor_por_ticker: dict[Ticker, str]  # vence o setor_cvm (empresas de setor CVM ambíguo)
    cnpj_por_ticker: dict[Ticker, LigacaoTicker]  # vence o FCA (código errado no formulário)

    def destinos_fora_da_matriz(self, setores_matriz: Collection[str]) -> list[str]:
        destinos = {*self.setor_cvm.values(), *self.setor_por_ticker.values()}
        return sorted(destinos - set(setores_matriz))
