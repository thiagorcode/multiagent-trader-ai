"""ClienteHttp: repete só falhas transitórias, com espera crescente, e desiste no limite."""

from collections.abc import Callable

import httpx
import pytest

from trader_ai.coletor.http import ClienteHttp, PoliticaRetentativa
from trader_ai.interfaces import ErroFonte, FonteIndisponivel

URL = "https://fonte.teste/dados"
Manipulador = Callable[[httpx.Request], httpx.Response]


def _cliente(respostas: list[Manipulador], esperas: list[float]) -> tuple[ClienteHttp, list[int]]:
    """Cliente cujo transporte devolve as respostas na ordem; registra chamadas e esperas."""
    chamadas: list[int] = []

    def manipulador(request: httpx.Request) -> httpx.Response:
        chamadas.append(1)
        return respostas[len(chamadas) - 1](request)

    cliente = ClienteHttp(
        politica=PoliticaRetentativa(tentativas=4, espera_inicial_s=1.0, fator=2.0),
        transporte=httpx.MockTransport(manipulador),
        dormir=esperas.append,  # não dorme: só anota quanto teria esperado
    )
    return cliente, chamadas


def ok(_: httpx.Request) -> httpx.Response:
    return httpx.Response(200, json=[{"x": 1}])


def status(codigo: int) -> Manipulador:
    return lambda _: httpx.Response(codigo, text="falhou")


def timeout(request: httpx.Request) -> httpx.Response:
    raise httpx.ReadTimeout("demorou demais", request=request)


def test_sucesso_de_primeira() -> None:
    esperas: list[float] = []
    cliente, chamadas = _cliente([ok], esperas)
    assert cliente.get_json(URL, {}).corpo == [{"x": 1}]
    assert len(chamadas) == 1 and esperas == []


def test_repete_5xx_e_timeout_com_backoff_exponencial() -> None:
    esperas: list[float] = []
    cliente, chamadas = _cliente([status(503), timeout, status(502), ok], esperas)
    assert cliente.get_json(URL, {}).status == 200
    assert len(chamadas) == 4
    # 1s, 2s, 4s (+ até 10% de jitter)
    for esperada, real in zip([1.0, 2.0, 4.0], esperas, strict=True):
        assert esperada <= real <= esperada * 1.1


def test_desiste_depois_do_limite() -> None:
    """Experimento F2.0: fonte fora do ar."""
    esperas: list[float] = []
    cliente, chamadas = _cliente([status(503)] * 4, esperas)
    with pytest.raises(FonteIndisponivel, match="após 4 tentativas"):
        cliente.get_json(URL, {})
    assert len(chamadas) == 4 and len(esperas) == 3  # não espera depois da última


@pytest.mark.parametrize("codigo", [400, 401, 403, 404])
def test_erro_permanente_nao_repete(codigo: int) -> None:
    esperas: list[float] = []
    cliente, chamadas = _cliente([status(codigo)], esperas)
    with pytest.raises(ErroFonte, match=f"HTTP {codigo}") as erro:
        cliente.get_json(URL, {})
    assert not isinstance(erro.value, FonteIndisponivel)
    assert len(chamadas) == 1 and esperas == []


def test_resposta_que_nao_e_json() -> None:
    esperas: list[float] = []
    cliente, _ = _cliente([lambda _: httpx.Response(200, text="<html>manutenção</html>")], esperas)
    with pytest.raises(ErroFonte, match="não é JSON"):
        cliente.get_json(URL, {})


def test_status_aceito_explicitamente() -> None:
    esperas: list[float] = []
    cliente, _ = _cliente([lambda _: httpx.Response(404, json={"erro": "x"})], esperas)
    assert cliente.get_json(URL, {}, aceitar=frozenset({200, 404})).status == 404


def test_espera_tem_teto() -> None:
    politica = PoliticaRetentativa(espera_inicial_s=1.0, fator=10.0, espera_max_s=5.0)
    assert politica.espera(5) <= 5.0 * 1.1
