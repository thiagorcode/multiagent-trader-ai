"""`trader montar-universo` de ponta a ponta num banco real: leitura, janela de pregões e upsert."""

from datetime import date, timedelta

import pytest
from sqlalchemy import Engine, text

from tests.banco.apoio import BancoTeste
from trader_ai.cli import main

PETRO = "33.000.167/0001-01"


def _preparar(admin: Engine) -> None:
    pregoes = [date(2026, 9, 1) + timedelta(days=i) for i in range(70)]  # 70 pregões no mercado
    with admin.begin() as c:
        c.execute(
            text(
                "INSERT INTO composicao_indices VALUES "
                "('IBOV', '2026-12-10', 'PETR4', 8, 1, 'f', now()),"
                "('IBOV', '2026-12-15', 'PETR4', 8, 1, 'f', now()),"
                "('IBOV', '2026-12-15', 'NOVA3', 1, 1, 'f', now()),"
                "('SMLL', '2026-12-15', 'NOVA3', 1, 1, 'f', now()),"
                "('IBOV', '2026-12-10', 'SAIU3', 1, 1, 'f', now()),"  # só na carteira antiga
                "('IDIV', '2026-12-15', 'TAEE11', 1, 1, 'f', now())"  # fora da base do config
            )
        )
        c.execute(
            text(
                "INSERT INTO codigos_negociacao VALUES "
                f"('PETR4', '{PETRO}', 'PETROBRAS', '1977-07-20', 'f', now()),"
                "('NOVA3', '11.111.111/0001-11', 'NOVA', '2026-01-05', 'f', now())"
            )
        )
        c.execute(
            text(
                "INSERT INTO empresas_cvm VALUES "
                f"('{PETRO}', '9512', 'PETROBRAS', 'Petróleo e Gás', 'f', now())"
            )
        )
        # PETR4: 30 mi/dia desde 2021; NOVA3: 9 mi/dia só nos últimos 7 pregões
        c.execute(
            text(
                "INSERT INTO precos_diarios (ticker, data, fechamento, volume_financeiro, fonte) "
                "VALUES ('PETR4', '2021-01-04', 30, 30000000, 'f')"
            )
        )
        for i, d in enumerate(pregoes):
            c.execute(
                text(
                    "INSERT INTO precos_diarios (ticker, data, fechamento, volume_financeiro, "
                    "fonte) VALUES ('PETR4', :d, 30, 30000000, 'f')"
                ),
                {"d": d},
            )
            if i >= 63:
                c.execute(
                    text(
                        "INSERT INTO precos_diarios (ticker, data, fechamento, volume_financeiro,"
                        " fonte) VALUES ('NOVA3', :d, 10, 9000000, 'f')"
                    ),
                    {"d": d},
                )


def test_montar_universo(
    banco: BancoTeste, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    _preparar(banco.engine("admin"))
    monkeypatch.setenv("DATABASE_URL", banco.url_app)

    assert main(["montar-universo", "--listagem", "precos"]) == 0
    saida = capsys.readouterr().out
    assert "universo: 2 ativos (carteira de 2026-12-15) · small caps: 1" in saida
    assert "gravados em ativos: 2 novos, 0 alterados, 0 iguais" in saida
    # o banco tem 70 pregões; a janela da config (63) é atendida, sem alerta
    assert "janela de liquidez: 63 pregões (2026-09-08 a 2026-11-09)" in saida
    assert "ALERTA" not in saida

    with banco.engine("leitura").connect() as c:
        linhas = c.execute(
            text(
                "SELECT ticker, setor, is_small_cap, liquidez_media, aprovado, motivo_exclusao,"
                " motivo_sem_setor FROM ativos ORDER BY ticker"
            )
        ).all()
    assert [tuple(x) for x in linhas] == [
        (
            "NOVA3",
            None,
            True,
            # 7 de 63 pregões com 9 mi -> 1 mi/dia (dia sem negócio = 0)
            pytest.approx(1_000_000),
            False,
            "liquidez: ADTV R$ 1,000,000 < R$ 3,000,000; listagem: desde 2026-11-03 (< 3 anos)",
            "CNPJ 11.111.111/0001-11 fora do cadastro da CVM",
        ),
        ("PETR4", "Petroleo_Gas", False, pytest.approx(30_000_000), True, None, None),
    ]

    # rodar de novo não muda nada; com a listagem do FCA (padrão), NOVA3 muda a data e segue fora
    assert main(["montar-universo", "--listagem", "precos"]) == 0
    assert "0 novos, 0 alterados, 2 iguais" in capsys.readouterr().out
    assert main(["montar-universo"]) == 0  # padrão: listagem do FCA
    assert "0 novos, 2 alterados, 0 iguais" in capsys.readouterr().out  # muda a fonte e a data
    with banco.engine("leitura").connect() as c:
        desde = c.execute(text("SELECT listado_desde FROM ativos WHERE ticker='NOVA3'")).scalar()
    assert desde == date(2026, 1, 5)


def test_sem_composicao_e_erro_registrado(
    banco: BancoTeste, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("DATABASE_URL", banco.url_app)
    assert main(["montar-universo"]) == 1
    assert "rode coletar-indices" in capsys.readouterr().err
    with banco.engine("leitura").connect() as c:
        assert c.execute(text("SELECT status FROM coletas")).scalar_one() == "erro"


def test_composicao_faltando_ou_desencontrada_e_erro(
    banco: BancoTeste, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("DATABASE_URL", banco.url_app)
    admin = banco.engine("admin")
    with admin.begin() as c:
        c.execute(
            text(
                "INSERT INTO composicao_indices VALUES ('IBOV','2026-12-15','PETR4',8,1,'f',now())"
            )
        )
    assert main(["montar-universo"]) == 1
    assert "sem composição de ['SMLL']" in capsys.readouterr().err

    with admin.begin() as c:
        c.execute(
            text(
                "INSERT INTO composicao_indices VALUES ('SMLL','2026-12-01','NOVA3',1,1,'f',now())"
            )
        )
    assert main(["montar-universo"]) == 1
    assert "datas distantes (IBOV 2026-12-15, SMLL 2026-12-01)" in capsys.readouterr().err
    with banco.engine("leitura").connect() as c:
        assert c.execute(text("SELECT count(*) FROM ativos")).scalar_one() == 0


def test_janela_curta_gera_alerta(
    banco: BancoTeste, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("DATABASE_URL", banco.url_app)
    with banco.engine("admin").begin() as c:
        c.execute(
            text(
                "INSERT INTO composicao_indices VALUES ('IBOV','2026-12-15','PETR4',8,1,'f',now()),"
                "('SMLL','2026-12-15','PETR4',8,1,'f',now())"
            )
        )
        c.execute(
            text(
                "INSERT INTO precos_diarios (ticker, data, fechamento, volume_financeiro, fonte) "
                "VALUES ('PETR4', '2026-12-11', 30, 30000000, 'f'),"
                "('PETR4', '2026-12-14', 30, 30000000, 'f')"
            )
        )
    assert main(["montar-universo"]) == 0
    saida = capsys.readouterr().out
    assert "janela de liquidez: 2 pregões (2026-12-11 a 2026-12-14)" in saida
    assert "ALERTA: a janela pede 63 pregões e o banco só tem 2" in saida


def test_ticker_que_sai_do_indice_e_regravado_como_excluido(
    banco: BancoTeste, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    from trader_ai.banco.universo import universo_atual

    admin = banco.engine("admin")
    _preparar(admin)
    monkeypatch.setenv("DATABASE_URL", banco.url_app)
    assert main(["montar-universo"]) == 0
    # rebalanceamento: NOVA3 sai do IBOV e do SMLL; PETR4 fica (o SMLL precisa ter alguém)
    with admin.begin() as c:
        c.execute(
            text(
                "INSERT INTO composicao_indices VALUES "
                "('IBOV', '2026-12-16', 'PETR4', 8, 1, 'f', now()),"
                "('SMLL', '2026-12-16', 'PETR4', 1, 1, 'f', now())"
            )
        )
    capsys.readouterr()
    assert main(["montar-universo"]) == 0
    saida = capsys.readouterr().out
    assert "universo: 1 ativos (carteira de 2026-12-16)" in saida
    assert "saíram dos índices (regravados como excluídos): NOVA3" in saida

    with banco.engine("leitura").connect() as c:
        atual = {a.ticker: a for a in universo_atual(c)}
    assert set(atual) == {"NOVA3", "PETR4"}
    assert atual["NOVA3"].motivo_exclusao == "fora de IBOV/SMLL em 2026-12-16"
    assert not atual["NOVA3"].is_small_cap and not atual["NOVA3"].aprovado
    assert atual["PETR4"].aprovado and atual["PETR4"].is_small_cap
    assert {a.data_referencia for a in atual.values()} == {date(2026, 12, 16)}
