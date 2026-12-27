"""Spec 007: histórico de importações. Todos os dados são fictícios.

`Importacao` é importada dentro das funções para cada critério falhar por si.
"""

import pytest
from django.contrib.auth import get_user_model
from django.db.models import ProtectedError
from django.utils import timezone

from cadastros.models import Curso, Turma

pytestmark = pytest.mark.django_db

TOTAIS = {"novos": 3, "inativados": 0}


@pytest.fixture
def turma():
    curso = Curso.objects.create(nome="Curso Exemplo")
    return Turma.objects.create(curso=curso, nome="1º ano")


@pytest.fixture
def usuario():
    return get_user_model().objects.create_user(username="pessoa.exemplo")


@pytest.fixture
def importar(turma, usuario):
    """Função, e não o objeto pronto, para a falha ser do teste e não da fixture."""

    def _importar():
        from cadastros.models import Importacao

        return Importacao.objects.create(
            turma=turma, modelo="modelo-exemplo", usuario=usuario, totais=TOTAIS
        )

    return _importar


@pytest.mark.parametrize("alvo", ["turma", "usuario"])
@pytest.mark.parametrize("por_consulta", [False, True], ids=["objeto", "consulta"])
def test_ca07_apagar_turma_ou_usuario_com_importacao_e_recusado(
    importar, alvo, por_consulta
):
    importacao = importar()
    objeto = getattr(importacao, alvo)
    consulta = type(objeto).objects.filter(pk=objeto.pk)

    with pytest.raises(ProtectedError):
        (consulta if por_consulta else objeto).delete()

    assert consulta.exists()
    assert type(importacao).objects.filter(pk=importacao.pk).exists()


def test_contrato_importacao_e_gravada_com_quando_preenchido(
    importar, turma, usuario
):
    antes = timezone.now()
    importacao = importar()
    depois = timezone.now()

    lida = type(importacao).objects.get()
    assert lida.turma == turma
    assert lida.usuario == usuario
    assert lida.modelo == "modelo-exemplo"
    assert lida.totais == TOTAIS
    assert timezone.is_aware(lida.quando)
    assert antes <= lida.quando <= depois
