"""Spec 010: dois salvamentos ao mesmo tempo. Todos os dados são fictícios.

A ordem é controlada pelas travas do PostgreSQL, sem sorte nem espera fixa.
"""

import threading
import time

import pytest
from django.db import connection, transaction

from cadastros import services
from cadastros.excecoes import RegraDeCadastro
from cadastros.models import Curso, Refeitorio, Turma

pytestmark = pytest.mark.django_db(transaction=True)

PRAZO = 10  # segundos


class OutraPessoa:
    """Roda `acao` em outra conexão e guarda o erro, se houver."""

    def __init__(self, acao):
        self.acao = acao
        self.erro = None
        self.linha = threading.Thread(target=self._rodar, daemon=True)

    def _rodar(self):
        try:
            self.acao()
        except Exception as erro:  # noqa: BLE001 - quem confere é o teste
            self.erro = erro
        finally:
            connection.close()

    def comecar(self):
        """Volta quando ela terminar ou estiver parada numa trava desta conexão."""
        self.linha.start()
        limite = time.monotonic() + PRAZO
        with connection.cursor() as cursor:
            while self.linha.is_alive():
                cursor.execute(
                    "SELECT EXISTS (SELECT 1 FROM pg_locks WHERE NOT granted"
                    " AND pg_backend_pid() = ANY(pg_blocking_pids(pid)))"
                )
                if cursor.fetchone()[0]:
                    return
                assert time.monotonic() < limite, "não terminou nem ficou esperando"
                time.sleep(0.01)

    def terminar(self):
        self.linha.join(timeout=PRAZO)
        assert not self.linha.is_alive()


@pytest.mark.parametrize(
    ("modelo", "salvar"),
    [(Curso, services.salvar_curso), (Refeitorio, services.salvar_refeitorio)],
    ids=["curso", "refeitorio"],
)
def test_contrato_impasse_na_troca_de_nomes_e_recusado(modelo, salvar):
    """Esta conexão troca os dois nomes; a outra pessoa tenta dar a A o nome de B.

    Ela trava A e espera por B. Só então esta conexão pede A, e o impasse é certo.
    Quem confere o impasse primeiro é derrubado. Os prazos garantem que seja a outra:
    com o padrão nas duas, um atraso da máquina derrubava a conexão do teste.
    """
    a = modelo.objects.create(nome="Exemplo A")
    b = modelo.objects.create(nome="Exemplo B")
    with pytest.raises(RegraDeCadastro) as repetido:
        salvar(a, nome="Exemplo B", ativo=True)

    def renomear():
        with connection.cursor() as cursor:
            cursor.execute("SET deadlock_timeout = '3s'")
        salvar(a, nome="Exemplo B", ativo=True)

    outra = OutraPessoa(renomear)

    with transaction.atomic():
        with connection.cursor() as cursor:
            cursor.execute(f"SET LOCAL lock_timeout = '{PRAZO}s'")
            cursor.execute("SET LOCAL deadlock_timeout = '1min'")
        modelo.objects.filter(pk=b.pk).update(nome="Provisório")
        outra.comecar()
        assert outra.linha.is_alive(), f"não esperou: {outra.erro!r}"
        modelo.objects.filter(pk=a.pk).update(nome="Exemplo B")
        modelo.objects.filter(pk=b.pk).update(nome="Exemplo A")
    outra.terminar()

    assert dict(modelo.objects.values_list("pk", "nome")) == {
        a.pk: "Exemplo B",
        b.pk: "Exemplo A",
    }
    assert isinstance(outra.erro, RegraDeCadastro), repr(outra.erro)
    assert str(outra.erro) == str(repetido.value)


@pytest.mark.parametrize("primeiro", ["curso", "turma"])
@pytest.mark.parametrize("caso", ["nova", "reativada", "movida"])
def test_contrato_inativar_curso_enquanto_turma_e_ativada(caso, primeiro):
    """O segundo começa antes de o primeiro confirmar, e é ele o recusado."""
    curso = Curso.objects.create(nome="Curso Exemplo")
    turma = None
    if caso == "reativada":
        turma = Turma.objects.create(curso=curso, nome="1º ano", ativa=False)
    elif caso == "movida":
        origem = Curso.objects.create(nome="Outro Curso")
        turma = Turma.objects.create(curso=origem, nome="1º ano")

    def inativar_curso():
        services.salvar_curso(curso, nome="Curso Exemplo", ativo=False)

    def ativar_turma():
        services.salvar_turma(turma, curso=curso, nome="1º ano", ordem=1, ativa=True)

    acoes = [inativar_curso, ativar_turma]
    if primeiro == "turma":
        acoes.reverse()
    outra = OutraPessoa(acoes[1])

    with transaction.atomic():
        acoes[0]()
        outra.comecar()
    outra.terminar()

    assert not Turma.objects.filter(ativa=True, curso__ativo=False).exists()
    assert isinstance(outra.erro, RegraDeCadastro), repr(outra.erro)
    assert Curso.objects.get(pk=curso.pk).ativo is (primeiro == "turma")
    assert curso.turma_set.filter(ativa=True).exists() is (primeiro == "turma")
