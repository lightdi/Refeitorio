"""Spec 013: importações ao mesmo tempo, com transações de verdade. Dados fictícios.

A ordem é controlada pelas travas do PostgreSQL, sem sorte nem espera fixa.
"""

import threading
import time

import pytest
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.db import connection, transaction
from django.test import Client

from cadastros import services
from cadastros.excecoes import RegraDeCadastro
from cadastros.models import Aluno, Curso, Importacao, Turma

from .test_importar import importar, planilha, previa_de
from .test_telas_importar import (
    DANTAS,
    PREVIA,
    abrir_previa,
    confere_sessao_limpa,
    confirmacao,
    enviar,
)

pytestmark = pytest.mark.django_db(transaction=True)

PRAZO = 20  # segundos


@pytest.fixture(scope="module", autouse=True)
def grupos_de_volta(django_db_setup, django_db_blocker):
    """`transaction=True` esvazia o banco no fim: recria os grupos da migração."""
    yield
    with django_db_blocker.unblock():
        for nome in ("Cardápio", "Alunos"):
            Group.objects.get_or_create(name=nome)


class OutraPessoa:
    """Roda `acao` em outra conexão e guarda o que ela devolveu ou o erro."""

    def __init__(self, acao):
        self.acao = acao
        self.saida = self.erro = self.conexao = None
        self.linha = threading.Thread(target=self._rodar, daemon=True)

    def _rodar(self):
        try:
            with connection.cursor() as cursor:
                cursor.execute("SELECT pg_backend_pid()")
                self.conexao = cursor.fetchone()[0]
            self.saida = self.acao()
        except Exception as erro:  # noqa: BLE001 - quem confere é o teste
            self.erro = erro
        finally:
            connection.close()

    def comecar(self):
        """Volta quando ela terminar ou estiver parada numa trava de alguém."""
        self.linha.start()
        limite = time.monotonic() + PRAZO
        with connection.cursor() as cursor:
            while self.linha.is_alive():
                if self.conexao:
                    cursor.execute(
                        "SELECT cardinality(pg_blocking_pids(%s)) > 0", [self.conexao]
                    )
                    if cursor.fetchone()[0]:
                        return
                assert time.monotonic() < limite, "não terminou nem ficou esperando"
                time.sleep(0.01)

    def terminar(self):
        self.linha.join(timeout=PRAZO)
        assert not self.linha.is_alive()


def ao_mesmo_tempo(primeira, segunda):
    """Confirma `primeira` só depois que `segunda` espera ou termina."""
    outra = OutraPessoa(segunda)
    with transaction.atomic():
        primeira()
        outra.comecar()
    outra.terminar()
    return outra


@pytest.fixture
def turmas():
    curso = Curso.objects.create(nome="Curso Exemplo")
    return [Turma.objects.create(curso=curso, nome=f"{n}º ano") for n in (1, 2, 3)]


@pytest.fixture
def usuario():
    return criar_usuario("pessoa.exemplo")


def criar_usuario(nome):
    return get_user_model().objects.create_user(
        username=nome, password="senha-ficticia-1", is_superuser=True
    )


def criar(turma, *matriculas, ativo=True):
    for matricula in matriculas:
        Aluno.objects.create(
            matricula=matricula, nome=f"Aluno Exemplo {matricula}", turma=turma, ativo=ativo
        )


def com(*matriculas):
    return planilha(*[(m, f"Aluno Exemplo {m}") for m in matriculas])


def pronta(turma, lida, usuario):
    """Calcula a prévia agora e devolve a gravação, para rodar depois."""
    assinatura = previa_de(turma, lida).assinatura
    return lambda: importar(turma, lida, usuario, assinatura, confirmou_inativos=True)


def alunos():
    return {a.pk: (a.turma_id, a.ativo) for a in Aluno.objects.all()}


def confere_recusado(outra):
    assert isinstance(outra.erro, RegraDeCadastro), repr(outra.erro)


# Turma inativada no mesmo instante


@pytest.mark.parametrize("primeiro", ["inativar", "importar"])
@pytest.mark.parametrize("caso", ["novo", "reativado", "movido"])
def test_contrato_importar_enquanto_a_turma_e_inativada(turmas, usuario, caso, primeiro):
    turma, origem, _ = turmas
    if caso == "reativado":
        criar(turma, "0012", ativo=False)
    elif caso == "movido":
        criar(origem, "0012")
    antes = alunos()
    gravar = pronta(turma, com("0012"), usuario)

    def inativar():
        services.salvar_turma(
            turma, curso=turma.curso, nome=turma.nome, ordem=0, ativa=False
        )

    if primeiro == "inativar":
        outra = ao_mesmo_tempo(inativar, gravar)
    else:
        outra = ao_mesmo_tempo(gravar, inativar)

    # O segundo é o recusado, e a turma inativa nunca fica com aluno ativo.
    confere_recusado(outra)
    importou = primeiro == "importar"
    assert Turma.objects.get(pk=turma.pk).ativa is importou
    assert alunos() == ({"0012": (turma.pk, True)} if importou else antes)
    assert Importacao.objects.count() == importou


# Duas importações: a segunda começa antes de a primeira confirmar


@pytest.mark.parametrize(
    "segunda", [["0001", "0002"], ["0002", "0003"]], ids=["igual", "outra"]
)
def test_ca07_duas_importacoes_na_mesma_turma(turmas, usuario, segunda):
    turma = turmas[0]
    criar(turma, "0001")

    outra = ao_mesmo_tempo(
        pronta(turma, com("0001", "0002"), usuario),
        pronta(turma, com(*segunda), usuario),
    )

    confere_recusado(outra)
    assert alunos() == {"0001": (turma.pk, True), "0002": (turma.pk, True)}
    assert Importacao.objects.count() == 1


@pytest.mark.parametrize("caso", ["novo", "novo-na-caixa", "ativo", "inativo"])
def test_ca07_duas_turmas_disputam_o_mesmo_aluno(turmas, usuario, caso):
    turma, vizinha, origem = turmas
    if caso in ("ativo", "inativo"):
        criar(origem, "ab12", ativo=caso == "ativo")
    criar(vizinha, "0050")

    outra = ao_mesmo_tempo(
        pronta(turma, com("ab12"), usuario),
        # Também inclui um e inativa outro, e nada disso pode ficar.
        pronta(vizinha, com("0001", "AB12" if caso == "novo-na-caixa" else "ab12"), usuario),
    )

    confere_recusado(outra)
    assert alunos() == {"ab12": (turma.pk, True), "0050": (vizinha.pk, True)}
    assert Importacao.objects.get().turma == turma


@pytest.mark.parametrize("caso", ["novos", "movidos", "trocados"])
def test_contrato_duas_importacoes_em_ordem_trocada_nao_dao_impasse(turmas, usuario, caso):
    """As duas precisam dos mesmos alunos, cada planilha numa ordem.

    Esta conexão segura o aluno 0200, do meio. A primeira importação para nele, e a
    segunda para nele ou na primeira. Se cada uma travasse na ordem da planilha, teria
    um aluno que a outra ainda vai pedir, e soltar o 0200 daria impasse certo.
    """
    turma, vizinha, origem = turmas
    if caso == "trocados":
        # Cada turma recebe um aluno que a outra perde.
        criar(vizinha, "0100")
        criar(turma, "0150")
        criar(origem, "0200")
        planilhas = [com("0100", "0200"), com("0150", "0200")]
    else:
        if caso == "movidos":
            criar(origem, "0100", "0200", "0300")
        planilhas = [com("0100", "0200", "0300"), com("0300", "0200", "0100")]
    destinos = [turma, vizinha]
    pessoas = [
        OutraPessoa(pronta(destino, lida, usuario))
        for destino, lida in zip(destinos, planilhas, strict=True)
    ]

    with transaction.atomic():
        if caso == "novos":
            criar(origem, "0200")
        else:
            Aluno.objects.select_for_update().get(pk="0200")
        pessoas[0].comecar()
        assert pessoas[0].linha.is_alive(), f"não esperou: {pessoas[0].erro!r}"
        pessoas[1].comecar()
        # O 0200 volta a ser como era na prévia das duas.
        transaction.set_rollback(True)
    for pessoa in pessoas:
        pessoa.terminar()

    # Uma grava tudo. A outra é recusada, porque o banco mudou, e não grava nada.
    [perdeu] = [numero for numero, pessoa in enumerate(pessoas) if pessoa.erro]
    confere_recusado(pessoas[perdeu])
    ganhou = 1 - perdeu
    destino = destinos[ganhou]
    assert Importacao.objects.get().turma == destino
    esperado = {linha.matricula: (destino.pk, True) for linha in planilhas[ganhou].linhas}
    if caso == "trocados":
        # Era da turma e não veio na planilha.
        esperado[["0150", "0100"][ganhou]] = (destino.pk, False)
    assert alunos() == esperado


# Pela tela: nunca erro 500


def confirmar(navegador, dados):
    return lambda: navegador.post(PREVIA, dados, follow=True)


@pytest.mark.parametrize("mesma_turma", [True, False], ids=["mesma-turma", "outra-turma"])
def test_ca07_duas_pessoas_confirmam_ao_mesmo_tempo(turmas, mesma_turma):
    turma = turmas[0]
    acoes = []
    for numero, destino in enumerate([turma, turma if mesma_turma else turmas[1]]):
        navegador = Client()
        navegador.force_login(criar_usuario(f"pessoa.exemplo{numero}"))
        enviar(navegador, destino, [DANTAS])
        acoes.append(confirmar(navegador, confirmacao(abrir_previa(navegador))))

    outra = ao_mesmo_tempo(*acoes)

    assert outra.erro is None, repr(outra.erro)
    assert outra.saida.status_code == 200
    # A segunda pessoa vê a prévia nova. Na outra turma, o aluno agora vem da primeira.
    assert outra.saida.request["PATH_INFO"] == PREVIA
    if not mesma_turma:
        assert DANTAS[1] in outra.saida.content.decode()
        assert turma.nome in outra.saida.content.decode()
    assert alunos() == {DANTAS[0]: (turma.pk, True)}
    assert Importacao.objects.count() == 1


def test_ca09_clique_duplo_grava_uma_vez_e_nao_devolve_os_nomes_a_sessao(turmas):
    """Os dois pedidos usam a mesma sessão. O segundo a leu antes de ela ser limpa."""
    navegador, repetido = Client(), Client()
    navegador.force_login(criar_usuario("pessoa.exemplo"))
    enviar(navegador, turmas[0], [DANTAS])
    dados = confirmacao(abrir_previa(navegador))
    repetido.cookies = navegador.cookies.copy()

    outra = ao_mesmo_tempo(confirmar(navegador, dados), confirmar(repetido, dados))

    assert outra.erro is None, repr(outra.erro)
    assert outra.saida.status_code == 200
    assert Importacao.objects.count() == 1
    assert alunos() == {DANTAS[0]: (turmas[0].pk, True)}
    confere_sessao_limpa()
