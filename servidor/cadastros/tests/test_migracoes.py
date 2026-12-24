"""Spec 002: migrações em dia com os modelos."""

import pytest
from django.core.management import call_command
from django.db.migrations.loader import MigrationLoader


@pytest.mark.parametrize("aplicacao", ["contas", "cadastros"])
def test_ca09_existe_migracao_inicial(aplicacao):
    migracoes = MigrationLoader(None).disk_migrations

    iniciais = [
        nome
        for (app, nome), migracao in migracoes.items()
        if app == aplicacao and migracao.initial
    ]
    assert iniciais, f"{aplicacao} não tem migração inicial"


@pytest.mark.django_db
def test_ca09_nao_ha_mudanca_de_modelo_sem_migracao():
    # Sem os modelos, o comando passaria sem conferir nada.
    from cadastros.models import Aluno, Curso, Refeitorio, Turma  # noqa: F401
    from contas.models import Usuario  # noqa: F401

    try:
        call_command("makemigrations", check=True, dry_run=True, verbosity=0)
    except SystemExit:
        pytest.fail("há mudança de modelo sem migração")
