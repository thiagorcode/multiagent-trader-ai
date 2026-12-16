"""FCA da CVM: leitura do ZIP no formato real (dez/2026) e coleta idempotente num banco real."""

import io
import zipfile
from datetime import date

import pytest
from sqlalchemy import text

from tests.banco.apoio import BancoTeste
from trader_ai.coletor.codigos import coletar_codigos
from trader_ai.coletor.cvm_fca import FonteCvmFca, ler_fca
from trader_ai.interfaces import CodigoNegociacao, ErroFonte

CABECALHO = (
    "CNPJ_Companhia;Data_Referencia;Versao;ID_Documento;Nome_Empresarial;Valor_Mobiliario;"
    "Sigla_Classe_Acao_Preferencial;Classe_Acao_Preferencial;Codigo_Negociacao;"
    "Composicao_BDR_Unit;Mercado;Sigla_Entidade_Administradora;Entidade_Administradora;"
    "Data_Inicio_Negociacao;Data_Fim_Negociacao;Segmento;Data_Inicio_Listagem;Data_Fim_Listagem\n"
)
PETRO = "33.000.167/0001-01"


def _l(cnpj: str, valor: str, codigo: str, mercado: str = "Bolsa", **kw: str) -> str:
    ref, versao = kw.get("ref", "2026-01-01"), kw.get("versao", "1")
    listagem, fim = kw.get("listagem", "1977-07-20"), kw.get("fim", "")
    return (
        f"{cnpj};{ref};{versao};1;EMPRESA {cnpj[:2]};{valor};;;{codigo};;{mercado};B3;B3;"
        f"2018-05-14;{fim};Nível 2;{listagem};\n"
    )


def _zip(csv: str, ano: int = 2026) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as z:
        z.writestr(f"fca_cia_aberta_valor_mobiliario_{ano}.csv", csv.encode("latin-1"))
    return buffer.getvalue()


def test_fica_so_acao_ou_unit_em_bolsa_com_codigo_de_ticker() -> None:
    csv = (
        CABECALHO
        + _l(PETRO, "Ações Preferenciais", "PETR4")
        + _l(PETRO, "Ações Ordinárias", "PETR3", fim="2019-10-28")  # fim não é confiável
        + _l("09.346.601/0001-25", "Ações Ordinárias", "B3SA3", listagem="")
        + _l("07.859.971/0001-30", "Units", "taee11")  # minúscula no FCA
        + _l("33.042.730/0001-04", "Ações Ordinárias", "4030")  # lixo: CSN
        + _l("08.902.291/0001-15", "Ações Ordinárias", "25585")  # lixo: CMIN
        + _l("30.306.294/0001-45", "Units", "000000")  # lixo: BTG
        + _l("00.249.786/0001-85", "Ações Ordinárias", "NÃO HÁ")
        + _l("11.111.111/0001-11", "Debêntures", "ABCD11", mercado="Balcão Organizado")
        + _l("22.222.222/0001-22", "Ações Ordinárias", "XPTO3", mercado="Balcão Não-Organizado")
    )
    codigos = {c.ticker: c for c in ler_fca(2026, _zip(csv))}
    assert set(codigos) == {"PETR4", "PETR3", "B3SA3", "TAEE11"}
    assert codigos["PETR3"].cnpj == codigos["PETR4"].cnpj == PETRO  # classes: ativos separados
    assert codigos["PETR4"].inicio_listagem == date(1977, 7, 20)
    assert codigos["B3SA3"].inicio_listagem is None
    assert codigos["PETR4"].fonte == "cvm:fca_2026"


def test_vale_o_ultimo_documento_e_conflito_de_cnpj_e_ignorado() -> None:
    csv = (
        CABECALHO
        + _l(PETRO, "Ações Preferenciais", "PETRX4", versao="1")  # versão antiga do FCA
        + _l(PETRO, "Ações Preferenciais", "PETR4", versao="2")
        + _l("11.111.111/0001-11", "Ações Ordinárias", "DUPL3")
        + _l("22.222.222/0001-22", "Ações Ordinárias", "DUPL3")
    )
    assert [c.ticker for c in ler_fca(2026, _zip(csv))] == ["PETR4"]


@pytest.mark.parametrize(
    "conteudo",
    [
        b"nao e zip",
        _zip(
            CABECALHO.replace("Codigo_Negociacao", "Codigo")  # coluna renomeada
            + _l(PETRO, "Ações Preferenciais", "PETR4")
        ),
        _zip(CABECALHO),  # vazio
        _zip(CABECALHO + _l(PETRO, "Ações Preferenciais", "PETR4"), ano=2025),  # CSV de outro ano
        _zip(CABECALHO + _l(PETRO, "Ações Preferenciais", "PETR4", versao="x")),
        _zip(CABECALHO + _l(PETRO, "Ações Preferenciais", "PETR4", listagem="20/07/1977")),
        _zip(CABECALHO + "33.000.167/0001-01;2026-01-01;1\n"),  # linha truncada
        # há linhas, mas nenhuma passa no filtro (ex.: a CVM mudou "Bolsa" para "BOLSA")
        _zip(CABECALHO + _l(PETRO, "Ações Preferenciais", "PETR4", mercado="BOLSA")),
    ],
)
def test_arquivo_invalido_e_erro_da_fonte(conteudo: bytes) -> None:
    with pytest.raises(ErroFonte):
        ler_fca(2026, conteudo)


class HttpFalso:
    def __init__(self, por_ano: dict[int, bytes]) -> None:
        self.por_ano = por_ano

    def get_bytes(self, url: str) -> bytes:
        return self.por_ano[int(url[-8:-4])]


def test_ano_atual_vazio_e_aceito_e_o_atual_prevalece() -> None:
    anterior = CABECALHO + _l(PETRO, "Ações Preferenciais", "PETR4", listagem="1977-07-20")
    anterior += _l("11.111.111/0001-11", "Ações Ordinárias", "VELH3")
    http = HttpFalso({2025: _zip(anterior, 2025), 2026: _zip(CABECALHO)})
    fonte = FonteCvmFca(http, date(2026, 1, 10))  # type: ignore[arg-type]
    assert {c.ticker for c in fonte.codigos()} == {"PETR4", "VELH3"}

    http.por_ano[2026] = _zip(CABECALHO + _l(PETRO, "Ações Preferenciais", "PETR4", listagem=""))
    (petr4,) = [c for c in fonte.codigos() if c.ticker == "PETR4"]
    assert (petr4.inicio_listagem, petr4.fonte) == (None, "cvm:fca_2026")

    http.por_ano[2025] = _zip(CABECALHO, 2025)  # o anterior vazio continua erro
    with pytest.raises(ErroFonte, match="vazio"):
        fonte.codigos()


class FonteFalsa:
    def __init__(self) -> None:
        self.cnpj = PETRO
        self.falhar = False

    def codigos(self) -> list[CodigoNegociacao]:
        if self.falhar:
            raise ErroFonte("FCA 2026: colunas ausentes ['Codigo_Negociacao']")
        return [CodigoNegociacao("PETR4", self.cnpj, "PETROBRAS", date(1977, 7, 20), "falsa")]


def test_coleta_idempotente_e_erro_vira_registro(banco: BancoTeste) -> None:
    app = banco.engine("app")
    fonte = FonteFalsa()
    hoje = date(2026, 12, 16)
    r = coletar_codigos(fonte, "falsa", app, hoje).resultado
    assert r and (r.novas, r.alteradas) == (1, 0)
    r = coletar_codigos(fonte, "falsa", app, hoje).resultado
    assert r and (r.novas, r.alteradas) == (0, 0)
    fonte.cnpj = "11.111.111/0001-11"  # código reaproveitado por outra companhia
    r = coletar_codigos(fonte, "falsa", app, hoje).resultado
    assert r and (r.novas, r.alteradas) == (0, 1)

    fonte.falhar = True
    assert coletar_codigos(fonte, "falsa", app, hoje).erro
    with app.connect() as c:
        assert c.execute(text("SELECT cnpj FROM codigos_negociacao")).scalar_one() == fonte.cnpj
        status = c.execute(text("SELECT status FROM coletas ORDER BY id")).scalars().all()
    assert status == ["sucesso", "sucesso", "sucesso", "erro"]
