"""Spec 004: rota de saúde do servidor."""

import socket

import pytest
from django.db import OperationalError, connection


@pytest.fixture
def banco_fora_do_ar(transactional_db, monkeypatch):
    """Aponta a conexão do Django para uma porta sem ninguém ouvindo.

    O erro é o verdadeiro, do driver, e o PostgreSQL dos testes segue no ar.
    """
    with socket.socket() as soquete:
        # Reservada sem `listen`: recusa conexão e ninguém mais a ocupa.
        soquete.bind(("127.0.0.1", 0))
        falsos = {
            "HOST": "127.0.0.1",
            "PORT": str(soquete.getsockname()[1]),
            "NAME": "banco_ficticio",
            "USER": "usuario_ficticio",
            "PASSWORD": "senha_ficticia",
        }
        connection.close()
        with monkeypatch.context() as troca:
            for chave, valor in falsos.items():
                troca.setitem(connection.settings_dict, chave, valor)
            with pytest.raises(OperationalError):
                connection.ensure_connection()
            yield falsos
            connection.close()


@pytest.mark.django_db
def test_ca01_saude_com_banco_no_ar_responde_200_e_ok_sem_login(client):
    resposta = client.get("/saude/")

    assert resposta.status_code == 200
    assert resposta.json() == {"situacao": "ok"}


@pytest.mark.parametrize("depurar", [False, True])
def test_ca02_saude_com_banco_fora_do_ar_responde_503_sem_detalhe(
    client, settings, banco_fora_do_ar, depurar
):
    settings.DEBUG = depurar

    resposta = client.get("/saude/")

    assert resposta.status_code == 503
    # A igualdade garante que não há nenhum outro campo no corpo.
    assert resposta.json() == {"situacao": "erro"}
    cabecalhos = str(dict(resposta.headers)).lower()
    for detalhe in (*banco_fora_do_ar.values(), "psycopg", "operationalerror"):
        assert detalhe.lower() not in cabecalhos
