"""Cadastro da CVM: leitura do CSV (sem internet) e gravação idempotente num banco real."""

from datetime import date

import pytest
from sqlalchemy import text

from tests.banco.apoio import BancoTeste
from trader_ai.coletor.cadastro import coletar_cadastro
from trader_ai.coletor.cvm_cadastro import ler_cadastro
from trader_ai.interfaces import EmpresaCadastro, ErroFonte

CABECALHO = "CNPJ_CIA;DENOM_SOCIAL;DT_REG;CD_CVM;SETOR_ATIV;SIT\n"
# Itaú: registro CANCELADA antigo + ATIVO; IRB: dois ATIVO iguais (balcão e bolsa)
CSV = (
    CABECALHO
    + "60.872.504/0001-23;ITAÚ UNIBANCO HOLDING S.A.;1977-07-20;1279;Bancos;CANCELADA\n"
    + "60.872.504/0001-23;ITAÚ UNIBANCO HOLDING S.A.;2002-12-30;19348;Bancos;ATIVO\n"
    + 2
    * "33.376.989/0001-91;IRB - BRASIL RESSEGUROS;2017-07-27;24180;Seguradoras e Corretoras;ATIVO\n"
)


def test_le_so_nao_canceladas_e_junta_duplicata_igual() -> None:
    empresas = ler_cadastro(CSV.encode("latin-1"))
    assert {(e.cnpj, e.cd_cvm, e.setor) for e in empresas} == {
        ("60.872.504/0001-23", "19348", "Bancos"),
        ("33.376.989/0001-91", "24180", "Seguradoras e Corretoras"),
    }
    assert next(e for e in empresas if e.cd_cvm == "19348").nome == "ITAÚ UNIBANCO HOLDING S.A."


@pytest.mark.parametrize(
    "conteudo",
    [
        CSV + "33.376.989/0001-91;IRB - BRASIL RESSEGUROS;2017;24180;Bancos;ATIVO\n",
        b"A;B\n1;2\n",  # colunas erradas
        CABECALHO,  # vazio
        CSV + "1;B;x\n",  # linha truncada
    ],
)
def test_cadastro_invalido_e_erro_da_fonte(conteudo: str | bytes) -> None:
    with pytest.raises(ErroFonte):
        ler_cadastro(conteudo if isinstance(conteudo, bytes) else conteudo.encode("latin-1"))


class FonteFalsa:
    def __init__(self) -> None:
        self.setor = "Bancos"

    def empresas(self) -> list[EmpresaCadastro]:
        return [EmpresaCadastro("60.872.504/0001-23", "19348", "ITAÚ", self.setor, "falsa")]


def test_coleta_idempotente_e_atualiza_setor(banco: BancoTeste) -> None:
    app = banco.engine("app")
    fonte = FonteFalsa()
    hoje = date(2026, 12, 16)
    r = coletar_cadastro(fonte, "falsa", app, hoje).resultado
    assert r and (r.novas, r.alteradas) == (1, 0)
    r = coletar_cadastro(fonte, "falsa", app, hoje).resultado
    assert r and (r.novas, r.alteradas) == (0, 0)
    fonte.setor = "Emp. Adm. Part. - Bancos"
    r = coletar_cadastro(fonte, "falsa", app, hoje).resultado
    assert r and (r.novas, r.alteradas) == (0, 1)
    with app.connect() as c:
        assert c.execute(text("SELECT setor FROM empresas_cvm")).scalar_one() == fonte.setor
