"""Spec 009, CA-04: dois superusuários tiram o acesso um do outro ao mesmo tempo.

Usa transações de verdade, por isso fica fora dos outros testes. Dados fictícios.
"""

import threading
import time

import pytest
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.db import connection, transaction

GRUPOS = ["Cardápio", "Alunos"]
LIMITE = 20  # segundos


def garantir_grupos():
    for nome in GRUPOS:
        Group.objects.get_or_create(name=nome)


@pytest.fixture
def grupos_de_volta(django_db_setup, django_db_blocker):
    """A limpeza do teste com transações apaga os grupos criados pela migração."""
    yield
    with django_db_blocker.unblock():
        garantir_grupos()


@pytest.fixture
def banco_de_verdade(grupos_de_volta, transactional_db):
    """A ordem importa: `grupos_de_volta` termina depois da limpeza do banco."""
    garantir_grupos()


def alguem_espera_esta_transacao():
    # pg_locks, e não pg_stat_activity: esta não se atualiza dentro da transação.
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT count(*) FROM pg_locks"
            " WHERE NOT granted AND pg_backend_pid() = ANY(pg_blocking_pids(pid))"
        )
        return cursor.fetchone()[0] > 0


@pytest.mark.parametrize(
    "mudanca",
    [
        pytest.param({"superusuario": False, "ativo": True}, id="rebaixar"),
        pytest.param({"superusuario": True, "ativo": False}, id="inativar"),
    ],
)
def test_ca04_dois_superusuarios_ao_mesmo_tempo_nao_deixam_o_sistema_sem_nenhum(
    banco_de_verdade, mudanca
):
    from contas.excecoes import RegraDeUsuario
    from contas.services import alterar_usuario

    Usuario = get_user_model()
    ana, bia = (
        Usuario.objects.create_user(username=login, is_superuser=True)
        for login in ("ana.exemplo", "bia.exemplo")
    )
    resultado = []

    def bia_altera_ana():
        try:
            alterar_usuario(
                ana, autor=bia, nome="Ana Exemplo", perfis=["Alunos"], **mudanca
            )
            resultado.append("alterou")
        except Exception as erro:  # Conferido no fim, fora da thread.
            resultado.append(erro)
        finally:
            connection.close()

    disputa = threading.Thread(target=bia_altera_ana, daemon=True)
    # A alteração de Ana só é confirmada depois que a de Bia espera ou termina.
    with transaction.atomic():
        alterar_usuario(
            Usuario.objects.get(pk=bia.pk),
            autor=Usuario.objects.get(pk=ana.pk),
            nome="Bia Exemplo",
            perfis=["Alunos"],
            **mudanca,
        )
        disputa.start()
        fim = time.monotonic() + LIMITE
        while disputa.is_alive() and not alguem_espera_esta_transacao():
            assert time.monotonic() < fim, "a segunda alteração não andou"
            time.sleep(0.02)
    disputa.join(LIMITE)

    assert not disputa.is_alive()
    ativos = Usuario.objects.filter(is_superuser=True, is_active=True)
    assert [u.username for u in ativos] == ["ana.exemplo"]
    assert len(resultado) == 1
    assert isinstance(resultado[0], RegraDeUsuario), repr(resultado[0])
