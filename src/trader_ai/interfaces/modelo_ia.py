"""Porta do modelo de IA. PROVISÓRIA: a prova de conceito do ADK (F4) pode mudar o desenho.

Ideia: o agente pede uma resposta ESTRUTURADA (um modelo Pydantic) e recebe junto os
metadados que a auditoria e o teto de custo exigem (regras 4 e 8 do CLAUDE.md).
"""

from dataclasses import dataclass
from typing import Protocol

from pydantic import BaseModel


@dataclass(frozen=True, slots=True)
class RespostaIA[S: BaseModel]:
    conteudo: S  # já validado contra o esquema pedido
    modelo: str  # id exato do modelo usado
    tokens_entrada: int
    tokens_saida: int


class ModeloIA(Protocol):
    def gerar[S: BaseModel](self, instrucoes: str, entrada: str, esquema: type[S]) -> RespostaIA[S]:
        """Gera uma resposta no formato `esquema`. Falha se o modelo não obedecer o esquema."""
        ...
