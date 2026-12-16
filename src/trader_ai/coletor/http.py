"""Cliente HTTP comum dos coletores: timeout em toda chamada e novas tentativas com backoff.

Só falhas TRANSITÓRIAS são repetidas (rede, timeout, 429, 5xx): tentar de novo pode
resolver. Falhas PERMANENTES (400, 404 inesperado, resposta malformada) falham na hora:
repetir só atrasaria o erro.
"""

import logging
import random
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any

import httpx

from trader_ai.interfaces import ErroFonte, FonteIndisponivel

log = logging.getLogger(__name__)

STATUS_TRANSITORIOS = frozenset({429, 500, 502, 503, 504})


@dataclass(frozen=True)
class PoliticaRetentativa:
    tentativas: int = 4  # total, contando a primeira
    espera_inicial_s: float = 1.0
    fator: float = 2.0  # backoff exponencial: 1s, 2s, 4s...
    espera_max_s: float = 30.0

    def espera(self, tentativa: int) -> float:
        """Espera antes da próxima tentativa (tentativa 1 = a que acabou de falhar).

        Jitter de até 10%: se várias coletas falharem juntas, não voltam todas no mesmo instante.
        """
        base = min(self.espera_inicial_s * self.fator ** (tentativa - 1), self.espera_max_s)
        return base * random.uniform(1.0, 1.1)


@dataclass(frozen=True)
class Resposta:
    status: int
    corpo: Any  # JSON decodificado


class ClienteHttp:
    def __init__(
        self,
        timeout_s: float = 30.0,
        politica: PoliticaRetentativa | None = None,
        transporte: httpx.BaseTransport | None = None,  # testes injetam um transporte falso
        dormir: Callable[[float], None] = time.sleep,  # testes injetam uma espera que não dorme
    ) -> None:
        self._politica = politica or PoliticaRetentativa()
        self._dormir = dormir
        self._cliente = httpx.Client(
            timeout=timeout_s,
            transport=transporte,
            headers={"Accept": "application/json", "User-Agent": "trader-ai/0.1"},
        )

    def get_json(
        self,
        url: str,
        params: Mapping[str, str] | None = None,
        aceitar: frozenset[int] = frozenset({200}),
    ) -> Resposta:
        """GET com novas tentativas. Devolve a resposta se o status estiver em `aceitar`.

        Sem `params`, a query que já estiver na URL vai intacta (com `params={}` o httpx a apaga).
        """
        r = self._get(url, params, aceitar, {})
        return Resposta(r.status_code, _json(r))

    def get_bytes(self, url: str) -> bytes:
        """GET de arquivo (ex.: ZIP) com as mesmas novas tentativas. Conteúdo inteiro em memória."""
        return self._get(url, None, frozenset({200}), {"Accept": "*/*"}).content

    def get_bytes_ou_nada(self, url: str) -> bytes | None:
        """Como `get_bytes`, mas 404 (arquivo que não existe, ex.: dia sem pregão) vira None."""
        r = self._get(url, None, frozenset({200, 404}), {"Accept": "*/*"})
        return None if r.status_code == 404 else r.content

    def _get(
        self,
        url: str,
        params: Mapping[str, str] | None,
        aceitar: frozenset[int],
        headers: Mapping[str, str],
    ) -> httpx.Response:
        p = self._politica
        for tentativa in range(1, p.tentativas + 1):
            try:
                r = self._cliente.get(url, params=params or None, headers=headers)
            except httpx.TransportError as e:  # timeout, conexão recusada, DNS...
                motivo = f"{type(e).__name__}: {e}"
            else:
                if r.status_code in aceitar:
                    return r
                if r.status_code not in STATUS_TRANSITORIOS:
                    raise ErroFonte(f"HTTP {r.status_code} em {r.url}: {r.text[:200]}")
                motivo = f"HTTP {r.status_code}"

            if tentativa == p.tentativas:
                raise FonteIndisponivel(f"{url}: {motivo} (após {p.tentativas} tentativas)")
            espera = p.espera(tentativa)
            log.warning("%s: %s; nova tentativa em %.1fs", url, motivo, espera)
            self._dormir(espera)
        raise AssertionError("inalcançável")  # pragma: no cover

    def fechar(self) -> None:
        self._cliente.close()


def _json(r: httpx.Response) -> Any:
    try:
        return r.json()
    except ValueError as e:
        raise ErroFonte(f"resposta não é JSON em {r.url}: {r.text[:200]}") from e
