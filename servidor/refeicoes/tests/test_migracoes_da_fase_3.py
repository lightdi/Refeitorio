"""Spec 020: migrações de `refeicoes` e `cardapios` em dia com os modelos."""

from importlib import import_module

import pytest
from django.core.management import call_command
from django.db import connection
from django.db.migrations.loader import MigrationLoader

MODELOS = {
    "refeicoes": ["Terminal", "Registro", "RegistroIncerto"],
    "cardapios": ["Foto", "Item", "Cardapio", "ItemDoCardapio"],
}


def modelos_de(aplicacao):
    modulo = import_module(f"{aplicacao}.models")
    return [getattr(modulo, nome) for nome in MODELOS[aplicacao]]


@pytest.mark.parametrize("aplicacao", MODELOS)
def test_contrato_existe_migracao_inicial(aplicacao):
    migracoes = MigrationLoader(None).disk_migrations

    iniciais = [
        nome
        for (app, nome), migracao in migracoes.items()
        if app == aplicacao and migracao.initial
    ]
    assert iniciais, f"{aplicacao} não tem migração inicial"


@pytest.mark.django_db
@pytest.mark.parametrize("aplicacao", MODELOS)
def test_contrato_migracoes_do_zero_criam_as_tabelas(aplicacao):
    """O banco de teste nasce vazio e só recebe as migrações."""
    tabelas = set(connection.introspection.table_names())

    faltam = {m._meta.db_table for m in modelos_de(aplicacao)} - tabelas
    assert not faltam


@pytest.mark.django_db
@pytest.mark.parametrize("aplicacao", MODELOS)
def test_contrato_nao_ha_mudanca_de_modelo_sem_migracao(aplicacao):
    # Sem os modelos, o comando passaria sem conferir nada.
    modelos_de(aplicacao)

    try:
        call_command(
            "makemigrations", aplicacao, check=True, dry_run=True, verbosity=0
        )
    except SystemExit:
        pytest.fail(f"há mudança de modelo sem migração em {aplicacao}")
