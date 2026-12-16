"""Ligação banco listado (CNPJ da CVM) -> conglomerado prudencial do IF.data (BCB)."""

from typing import Annotated

from pydantic import Field, field_validator

from trader_ai.config.base import Modelo


class LigacaoBanco(Modelo):
    cnpj: Annotated[str, Field(pattern=r"^\d{2}\.\d{3}\.\d{3}/\d{4}-\d{2}$")]  # como empresas_cvm
    conglomerado: Annotated[str, Field(pattern=r"^C\d{7}$")]  # CodConglomeradoPrudencial
    evidencia: Annotated[str, Field(min_length=1)]  # nome no IF.data e CNPJ do líder


class BancosIfData(Modelo):
    versao: int
    bancos: list[LigacaoBanco]

    @field_validator("bancos")
    @classmethod
    def _sem_repeticao(cls, bancos: list[LigacaoBanco]) -> list[LigacaoBanco]:
        # conglomerado repetido = duas listadas com as métricas de um mesmo grupo (controlada)
        for campo in ("cnpj", "conglomerado"):
            valores = [getattr(b, campo) for b in bancos]
            if repetidos := sorted({v for v in valores if valores.count(v) > 1}):
                raise ValueError(f"{campo} repetido: {repetidos}")
        return bancos
