"""Spec 011: duas gravações ao mesmo tempo, com transações de verdade. Dados fictícios.

Uma gravação fica sem confirmar até a outra esperar por ela ou terminar. Assim o
resultado não depende da velocidade da máquina.
"""

import threading
import time

import pytest
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.db import connection, transaction
from django.test import Client

from cadastros.models import Aluno, Curso, Turma

pytestmark = pytest.mark.django_db(transaction=True)


@pytest.fixture(scope="module", autouse=True)
def grupos_de_volta(django_db_setup, django_db_blocker):
    """`transaction=True` esvazia o banco no fim: recria os grupos da migração."""
    yield
    with django_db_blocker.unblock():
        for nome in ("Cardápio", "Alunos"):
            Group.objects.get_or_create(name=nome)


@pytest.fixture
def turma():
    curso = Curso.objects.create(nome="Curso Exemplo")
    return Turma.objects.create(curso=curso, nome="Turma Disputada")


def ao_mesmo_tempo(primeira, segunda):
    """Confirma `primeira` só depois que `segunda` espera ou termina.

    Devolve o que `segunda` devolveu ou a exceção dela.
    """
    resultado = {}

    def executar():
        try:
            resultado["saida"] = segunda()
        except Exception as erro:  # noqa: BLE001 - quem chamou confere
            resultado["saida"] = erro
        finally:
            connection.close()

    linha = threading.Thread(target=executar, daemon=True)
    with transaction.atomic(), connection.cursor() as cursor:
        primeira()
        linha.start()
        limite = time.monotonic() + 20
        esperando = False
        while linha.is_alive() and not esperando and time.monotonic() < limite:
            cursor.execute(
                "SELECT EXISTS (SELECT 1 FROM pg_locks WHERE NOT granted"
                " AND pg_backend_pid() = ANY(pg_blocking_pids(pid)))"
            )
            esperando = cursor.fetchone()[0]
            time.sleep(0.02)
    linha.join(timeout=20)
    assert not linha.is_alive()
    return resultado["saida"]


def preparar(acao, turma):
    """Devolve a gravação que põe um aluno ativo na turma disputada."""
    from cadastros.services import alterar_aluno, incluir_aluno

    nome = "Aluno Exemplo Almeida"
    if acao == "incluir":
        return lambda: incluir_aluno(matricula="0012", nome=nome, turma=turma)
    if acao == "reativar":
        origem = turma
    else:
        origem = Turma.objects.create(curso=turma.curso, nome="Turma de Origem")
    aluno = Aluno.objects.create(
        matricula="0012", nome=nome, turma=origem, ativo=acao == "mover"
    )
    return lambda: alterar_aluno(aluno, nome=nome, turma=turma, ativo=True)


def inativar(turma):
    from cadastros.services import salvar_turma

    return salvar_turma(turma, curso=turma.curso, nome=turma.nome, ordem=0, ativa=False)


def ativos_na_turma(turma):
    return Aluno.objects.filter(turma=turma, ativo=True).count()


@pytest.mark.parametrize("acao", ["incluir", "reativar", "mover"])
def test_contrato_turma_inativada_primeiro_recusa_o_aluno(turma, acao):
    from cadastros.excecoes import RegraDeCadastro

    gravar_aluno = preparar(acao, turma)

    saida = ao_mesmo_tempo(lambda: inativar(turma), gravar_aluno)

    assert isinstance(saida, RegraDeCadastro), repr(saida)
    assert Turma.objects.get(pk=turma.pk).ativa is False
    assert ativos_na_turma(turma) == 0


@pytest.mark.parametrize("acao", ["incluir", "reativar", "mover"])
def test_contrato_aluno_gravado_primeiro_impede_inativar_a_turma(turma, acao):
    from cadastros.excecoes import RegraDeCadastro

    gravar_aluno = preparar(acao, turma)

    saida = ao_mesmo_tempo(gravar_aluno, lambda: inativar(turma))

    assert isinstance(saida, RegraDeCadastro), repr(saida)
    assert Turma.objects.get(pk=turma.pk).ativa is True
    assert ativos_na_turma(turma) == 1


def test_ca04_mesma_matricula_ao_mesmo_tempo_nao_da_erro_500(turma):
    outra = Turma.objects.create(curso=turma.curso, nome="Outra Turma")
    navegador = Client()
    navegador.force_login(
        get_user_model().objects.create_user(
            username="pessoa.exemplo", password="senha-ficticia-1", is_superuser=True
        )
    )
    assert navegador.get("/alunos/novo/").status_code == 200
    dados = {"matricula": "0012", "nome": "Aluna Exemplo Dantas", "turma": outra.pk}

    resposta = ao_mesmo_tempo(
        lambda: Aluno.objects.create(
            matricula="0012", nome="Aluno Exemplo Almeida", turma=turma
        ),
        lambda: navegador.post("/alunos/novo/", dados),
    )

    assert getattr(resposta, "status_code", resposta) == 200
    assert 'href="/alunos/0012/"' in resposta.content.decode()
    lido = Aluno.objects.get()
    assert (lido.nome, lido.turma) == ("Aluno Exemplo Almeida", turma)


def test_ca04_matricula_que_so_muda_a_caixa_ao_mesmo_tempo_grava_uma(turma):
    from cadastros.excecoes import RegraDeCadastro
    from cadastros.services import incluir_aluno

    # Em turmas diferentes, a trava da turma não ajuda: quem decide é o banco.
    outra = Turma.objects.create(curso=turma.curso, nome="Outra Turma")
    nome = "Aluno Exemplo Almeida"

    saida = ao_mesmo_tempo(
        lambda: incluir_aluno(matricula="ab1", nome=nome, turma=turma),
        lambda: incluir_aluno(matricula="AB1", nome=nome, turma=outra),
    )

    assert isinstance(saida, RegraDeCadastro), repr(saida)
    assert list(Aluno.objects.values_list("pk", "turma")) == [("ab1", turma.pk)]
