"""Spec 022: envios ao mesmo tempo, com transações de verdade. Dados fictícios."""

import threading
import time
import uuid

import pytest
from django.contrib.auth.models import Group
from django.db import OperationalError, connection, transaction

from refeicoes.models import Registro, RegistroIncerto
from test_modelos_refeicoes import criar_aluno, criar_turma
from test_receber_registros import (
    ID_JA_USADO,
    MEIO_DIA,
    MINUTO,
    OUTRO_TOKEN,
    TOKEN,
    alunos_ficticios,
    conferir,
    do_json,
    enviar,
    grava_registro,
    gravado,
    ids,
    linhas,
    registro,
    terminal_com_token,
)

pytestmark = pytest.mark.django_db(transaction=True)

PRAZO = 30  # segundos
RODADAS = 8


@pytest.fixture(scope="module", autouse=True)
def grupos_de_volta(django_db_setup, django_db_blocker):
    """`transaction=True` esvazia o banco no fim: recria os grupos da migração."""
    yield
    with django_db_blocker.unblock():
        for nome in ("Cardápio", "Alunos"):
            Group.objects.get_or_create(name=nome)


@pytest.fixture
def terminal():
    return terminal_com_token(TOKEN)


@pytest.fixture
def outro_terminal():
    return terminal_com_token(OUTRO_TOKEN, "Outro Terminal")


@pytest.fixture
def turma():
    return criar_turma()


class Envio:
    """Um envio em outra conexão, com a resposta ou o erro guardados."""

    def __init__(self, lote, token=TOKEN, largada=None):
        self.lote, self.token, self.largada = lote, token, largada
        self.resposta = self.erro = None
        self.disputas = []
        self.linha = threading.Thread(target=self._rodar, daemon=True)
        self.linha.start()

    def _rodar(self):
        try:
            with connection.cursor() as cursor:
                cursor.execute("SELECT 1")  # abre a conexão antes da largada
            if self.largada:
                self.largada.wait(PRAZO)
            with connection.execute_wrapper(self._anotar_disputa):
                self.resposta = enviar(*self.lote, token=self.token)
        except Exception as erro:  # noqa: BLE001 - conferido em `fim`, fora da thread
            self.erro = erro
        finally:
            connection.close()

    def _anotar_disputa(self, execute, sql, params, many, context):
        try:
            return execute(sql, params, many, context)
        except OperationalError as erro:
            self.disputas.append(type(erro.__cause__).__name__)
            raise

    def fim(self):
        self.linha.join(PRAZO)
        assert not self.linha.is_alive(), "o envio ficou preso"
        assert self.erro is None, repr(self.erro)
        return self.resposta


def ao_mesmo_tempo(*envios):
    """Cada envio é (lote, token). Devolve as respostas na mesma ordem.

    Com a gravação em ordem fixa, um espera o outro e o banco não recusa nenhum.
    """
    largada = threading.Barrier(len(envios))
    abertos = [Envio(lote, token, largada) for lote, token in envios]
    respostas = [envio.fim() for envio in abertos]
    assert [envio.disputas for envio in abertos] == [[]] * len(abertos)
    return respostas


def enviar_durante(mudar, *lote, token=TOKEN):
    """Envia enquanto `mudar` já gravou e ainda não confirmou.

    A confirmação só vem quando o envio terminou ou está parado nesta transação.
    """
    with transaction.atomic(), connection.cursor() as cursor:
        mudar()
        envio = Envio(lote, token)
        limite = time.monotonic() + PRAZO
        esperando = False
        while envio.linha.is_alive() and not esperando:
            assert time.monotonic() < limite, "não terminou nem ficou esperando"
            cursor.execute(
                "SELECT EXISTS (SELECT 1 FROM pg_locks WHERE NOT granted"
                " AND pg_backend_pid() = ANY(pg_blocking_pids(pid)))"
            )
            esperando = cursor.fetchone()[0]
            time.sleep(0.01)
    return envio.fim()


# CA-02


@pytest.mark.parametrize("incerta", [False, True], ids=["certos", "incertos"])
def test_ca02_mesmo_lote_em_ordens_opostas(terminal, turma, incerta):
    alunos = alunos_ficticios(turma, 150)
    modelo = RegistroIncerto if incerta else Registro
    for rodada in range(RODADAS):
        em = MEIO_DIA + MINUTO * rodada
        lote = [registro(aluno, em, data_incerta=incerta) for aluno in alunos]

        respostas = ao_mesmo_tempo((lote, TOKEN), (lote[::-1], TOKEN))

        for resposta in respostas:
            conferir(resposta, aceitos=lote)
        assert modelo.objects.filter(registrado_em=em).count() == len(alunos)
        # Os certos atualizam o mesmo registro. Os incertos têm `id` novo a cada rodada.
        assert modelo.objects.count() == len(alunos) * (rodada + 1 if incerta else 1)


def test_ca02_dois_terminais_com_os_mesmos_alunos_em_ordens_opostas(
    terminal, outro_terminal, turma
):
    """Em cada aluno, vale o terminal que tem a hora maior, não o que chegou depois."""
    alunos = alunos_ficticios(turma, 150)
    for rodada in range(RODADAS):
        base = MEIO_DIA + MINUTO * rodada * 2
        um = [registro(a, base + MINUTO * (n % 2)) for n, a in enumerate(alunos)]
        dois = [registro(a, base + MINUTO * (1 - n % 2)) for n, a in enumerate(alunos)]

        respostas = ao_mesmo_tempo((um, TOKEN), (dois[::-1], OUTRO_TOKEN))

        conferir(respostas[0], aceitos=um)
        conferir(respostas[1], aceitos=dois)
        esperado = {
            a.pk: (base + MINUTO, (terminal if n % 2 else outro_terminal).pk)
            for n, a in enumerate(alunos)
        }
        assert {
            r["aluno_id"]: (r["registrado_em"], r["terminal_id"]) for r in linhas()
        } == esperado


@pytest.mark.parametrize("quem_vale", ["o-que-chega", "o-que-estava-gravando"])
def test_ca02_mesmo_aluno_gravado_pelo_outro_terminal_durante_o_envio(
    terminal, outro_terminal, turma, quem_vale
):
    aluno = criar_aluno(turma)
    diferenca = MINUTO if quem_vale == "o-que-chega" else -MINUTO
    enviado = registro(aluno, MEIO_DIA + diferenca, vai_comer=False)

    resposta = enviar_durante(lambda: gravado(aluno, outro_terminal), enviado)

    conferir(resposta, aceitos=[enviado])
    lido = Registro.objects.get()
    if quem_vale == "o-que-chega":
        esperado = (terminal, terminal.refeitorio, False, MEIO_DIA + MINUTO)
    else:
        esperado = (outro_terminal, outro_terminal.refeitorio, True, MEIO_DIA)
    assert (lido.terminal, lido.refeitorio, lido.vai_comer, lido.registrado_em) == esperado


def test_ca02_id_usado_por_outro_aluno_durante_o_envio(terminal, outro_terminal, turma):
    aluno = criar_aluno(turma)
    bia = criar_aluno(turma, "00456", "Aluna Exemplo Barros")
    ruim, bom = registro(aluno), registro(aluno, refeicao="janta")

    resposta = enviar_durante(
        lambda: gravado(bia, outro_terminal, id=uuid.UUID(ruim["id"])), ruim, bom
    )

    conferir(resposta, aceitos=[bom], recusados={ruim["id"]: ID_JA_USADO})
    assert Registro.objects.get(pk=ruim["id"]).aluno == bia
    assert {str(r["id"]) for r in linhas()} == ids(ruim, bom)


# Disputa recusada pelo banco


def com_disputa(vezes, *lote):
    """Nas primeiras `vezes`, o PostgreSQL recusa a gravação com o erro de disputa."""
    tentativas = []

    def recusar(execute, sql, params, many, context):
        if grava_registro(sql) and len(tentativas) < vezes:
            tentativas.append(sql)
            assert len(tentativas) < 1000, "repete sem parar"
            sql = (
                "DO $$ BEGIN RAISE EXCEPTION 'disputa ficticia'"
                " USING ERRCODE = 'deadlock_detected'; END $$"
            )
            return execute(sql, None, False, context)
        return execute(sql, params, many, context)

    with connection.execute_wrapper(recusar):
        resposta = enviar(*lote)
    assert tentativas, "a gravação não passou pela disputa"
    return resposta


def test_ca02_disputa_recusada_pelo_banco_e_repetida_pelo_servidor(terminal, turma):
    lote = [registro(aluno) for aluno in alunos_ficticios(turma, 3)]
    lote.append(registro(criar_aluno(turma), data_incerta=True))

    conferir(com_disputa(1, *lote), aceitos=lote)

    assert {str(r["id"]) for r in linhas() + linhas(RegistroIncerto)} == ids(*lote)


def test_ca02_disputa_que_nao_acaba_responde_em_json_e_o_reenvio_grava(terminal, turma):
    lote = [registro(aluno) for aluno in alunos_ficticios(turma, 3)]

    resposta = com_disputa(float("inf"), *lote)

    assert resposta.status_code in (500, 503)
    do_json(resposta, resposta.status_code)
    assert linhas() == []
    conferir(enviar(*lote), aceitos=lote)
