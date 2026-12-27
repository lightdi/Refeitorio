"""Spec 002: refeitórios, cursos, turmas e alunos. Todos os dados são fictícios.

Os modelos são importados dentro das funções para cada critério falhar por si.
"""

import pytest
from django.db import IntegrityError, transaction
from django.db.models import ProtectedError

pytestmark = pytest.mark.django_db


def criar_curso(nome="Curso Exemplo"):
    from cadastros.models import Curso

    return Curso.objects.create(nome=nome)


def criar_turma(curso=None, nome="1º ano", **campos):
    from cadastros.models import Turma

    return Turma.objects.create(curso=curso or criar_curso(), nome=nome, **campos)


def criar_aluno(turma=None, matricula="00123", nome="Aluno Exemplo Almeida", **campos):
    from cadastros.models import Aluno

    return Aluno.objects.create(
        matricula=matricula, nome=nome, turma=turma or criar_turma(), **campos
    )


def modelo_por_nome(nome):
    from cadastros import models

    return getattr(models, nome)


# Matrícula


@pytest.mark.parametrize("matricula", ["00123", "000000000123", "202500000001"])
def test_ca01_matricula_volta_do_banco_como_texto(matricula):
    from cadastros.models import Aluno

    criar_aluno(matricula=matricula)

    lida = Aluno.objects.get().matricula
    assert isinstance(lida, str)
    assert lida == matricula


def test_ca01_zeros_a_esquerda_diferenciam_matriculas():
    from cadastros.models import Aluno

    turma = criar_turma()
    criar_aluno(turma, matricula="00123")
    criar_aluno(turma, matricula="123", nome="Aluna Exemplo Barros")

    assert Aluno.objects.get(pk="00123").nome == "Aluno Exemplo Almeida"
    assert Aluno.objects.get(pk="123").nome == "Aluna Exemplo Barros"


@pytest.mark.parametrize("ativo", [True, False])
def test_ca02_matricula_repetida_e_recusada(ativo):
    from cadastros.models import Aluno

    turma = criar_turma()
    criar_aluno(turma, ativo=ativo)

    with pytest.raises(IntegrityError), transaction.atomic():
        criar_aluno(turma, nome="Aluna Exemplo Barros")

    assert Aluno.objects.get().nome == "Aluno Exemplo Almeida"


def test_ca03_matricula_vazia_e_recusada():
    from cadastros.models import Aluno

    turma = criar_turma()
    criar_aluno(turma)

    with pytest.raises(IntegrityError), transaction.atomic():
        criar_aluno(turma, matricula="", nome="Aluna Exemplo Barros")

    assert Aluno.objects.count() == 1


# Nomes repetidos


@pytest.mark.parametrize("nome_do_modelo", ["Refeitorio", "Curso"])
@pytest.mark.parametrize("repetido", ["Informática", "informática", "INFORMÁTICA"])
def test_ca04_nome_repetido_e_recusado_sem_diferenciar_maiusculas(
    nome_do_modelo, repetido
):
    modelo = modelo_por_nome(nome_do_modelo)
    modelo.objects.create(nome="Informática")

    with pytest.raises(IntegrityError), transaction.atomic():
        modelo.objects.create(nome=repetido)

    assert modelo.objects.get().nome == "Informática"


@pytest.mark.parametrize("nome_do_modelo", ["Refeitorio", "Curso"])
def test_ca04_renomear_para_nome_existente_e_recusado(nome_do_modelo):
    modelo = modelo_por_nome(nome_do_modelo)
    modelo.objects.create(nome="Exemplo Um")
    outro = modelo.objects.create(nome="Exemplo Dois")

    outro.nome = "EXEMPLO UM"
    with pytest.raises(IntegrityError), transaction.atomic():
        outro.save()


@pytest.mark.parametrize("repetido", ["1º ano", "1º ANO"])
def test_ca05_turma_repetida_no_mesmo_curso_e_recusada(repetido):
    from cadastros.models import Turma

    curso = criar_curso()
    criar_turma(curso, "1º ano")

    with pytest.raises(IntegrityError), transaction.atomic():
        criar_turma(curso, repetido)

    assert Turma.objects.count() == 1


def test_ca05_mesma_turma_em_outro_curso_e_aceita():
    from cadastros.models import Turma

    criar_turma(criar_curso("Curso Um"), "1º ano")
    criar_turma(criar_curso("Curso Dois"), "1º ano")

    assert Turma.objects.filter(nome="1º ano").count() == 2


# Exclusão


def test_ca06_apagar_um_aluno_e_proibido():
    from cadastros.excecoes import ExclusaoProibida
    from cadastros.models import Aluno

    aluno = criar_aluno()

    with pytest.raises(ExclusaoProibida):
        aluno.delete()

    assert Aluno.objects.filter(matricula="00123").exists()


def test_ca06_apagar_alunos_por_consulta_e_proibido():
    from cadastros.excecoes import ExclusaoProibida
    from cadastros.models import Aluno

    turma = criar_turma()
    criar_aluno(turma)
    criar_aluno(turma, matricula="00124", nome="Aluna Exemplo Barros", ativo=False)

    with pytest.raises(ExclusaoProibida):
        Aluno.objects.filter(turma=turma).delete()

    assert Aluno.objects.count() == 2


def test_ca07_curso_com_turma_nao_pode_ser_apagado():
    from cadastros.models import Curso, Turma

    curso = criar_curso()
    criar_turma(curso)

    with pytest.raises(ProtectedError):
        curso.delete()

    assert Curso.objects.count() == 1
    assert Turma.objects.count() == 1


@pytest.mark.parametrize("ativo", [True, False])
def test_ca07_turma_com_aluno_nao_pode_ser_apagada(ativo):
    from cadastros.models import Aluno, Turma

    turma = criar_turma()
    criar_aluno(turma, ativo=ativo)

    with pytest.raises(ProtectedError):
        turma.delete()

    assert Turma.objects.count() == 1
    assert Aluno.objects.count() == 1


# Contrato sem critério próprio: valores padrão e ordem


def test_contrato_valores_padrao():
    from cadastros.models import Aluno, Curso, Refeitorio, Turma

    Refeitorio.objects.create(nome="Refeitório Exemplo")
    criar_aluno()

    assert Refeitorio.objects.get().ativo is True
    assert Curso.objects.get().ativo is True
    assert Turma.objects.get().ordem == 0
    assert Turma.objects.get().ativa is True
    assert Aluno.objects.get().ativo is True


def test_contrato_turmas_em_ordem_e_depois_por_nome():
    from cadastros.models import Turma

    curso = criar_curso()
    criar_turma(curso, "Turma A", ordem=2)
    criar_turma(curso, "Turma C", ordem=1)
    criar_turma(curso, "Turma B", ordem=1)

    nomes = [turma.nome for turma in Turma.objects.all()]
    assert nomes == ["Turma B", "Turma C", "Turma A"]


@pytest.mark.parametrize("nome_do_modelo", ["Refeitorio", "Curso"])
def test_contrato_refeitorios_e_cursos_por_nome(nome_do_modelo):
    modelo = modelo_por_nome(nome_do_modelo)
    for nome in ("Exemplo B", "Exemplo C", "Exemplo A"):
        modelo.objects.create(nome=nome)

    nomes = [objeto.nome for objeto in modelo.objects.all()]
    assert nomes == ["Exemplo A", "Exemplo B", "Exemplo C"]


def test_contrato_alunos_por_nome():
    from cadastros.models import Aluno

    turma = criar_turma()
    criar_aluno(turma, matricula="1", nome="Carla Exemplo")
    criar_aluno(turma, matricula="2", nome="Ana Exemplo")
    criar_aluno(turma, matricula="3", nome="Bruno Exemplo")

    nomes = [aluno.nome for aluno in Aluno.objects.all()]
    assert nomes == ["Ana Exemplo", "Bruno Exemplo", "Carla Exemplo"]
