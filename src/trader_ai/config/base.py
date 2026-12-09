"""Tipos e classe base compartilhados pelos modelos de configuração."""

import math
from collections.abc import Iterable
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field

# Tolerância para somas de float: 0.35 + 0.25 + 0.20 + 0.10 + 0.10 não dá 1.0 exato em binário.
TOLERANCIA_SOMA = 1e-9

Nota = Annotated[int, Field(ge=1, le=10, description="Nota de 1 a 10")]
Fracao = Annotated[float, Field(ge=0, le=1, description="Proporção entre 0 e 1 (0.15 = 15%)")]
Sensibilidade = Annotated[int, Field(ge=-2, le=2, description="Sensibilidade setor x fator")]


class Modelo(BaseModel):
    """Base de todos os modelos de config.

    extra="forbid": chave desconhecida no YAML é erro (pega erro de digitação, ex.: `pesso`).
    frozen=True: a config não muda depois de carregada; a execução usa exatamente o que leu.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)


def exigir_soma_um(valores: Iterable[float], onde: str) -> None:
    """Falha se os valores não somarem 1 (dentro da tolerância de float)."""
    soma = sum(valores)
    if not math.isclose(soma, 1.0, abs_tol=TOLERANCIA_SOMA):
        raise ValueError(f"{onde}: soma {soma:.6g}, esperado 1")
