"""Spec 022: envios ao mesmo tempo, com transações de verdade. Dados fictícios."""

import re
import threading
import time
import uuid

import pytest
from django.contrib.auth.models import Group
from django.db import DatabaseError, OperationalError, connection, transaction

from refeicoes.models import Registro, RegistroIncerto, Terminal
from test_modelos_refeicoes import criar_aluno, criar_refeitorio, criar_turma
from test_receber_registros import (
    ID_JA_USADO,
    INCERTO_RESOLVIDO,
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
    incerto_guardado,
    linhas,
    registro,
    resolver,
    resumo,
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


def test_ca02_incertos_que_viram_certos_em_ordens_opostas(terminal, turma):
    alunos = alunos_ficticios(turma, 100)
    for rodada in range(1, RODADAS + 1):
        em = MEIO_DIA + MINUTO * rodada
        lote = [
            registro(aluno, em, id=str(incerto_guardado(aluno, terminal).pk))
            for aluno in alunos
        ]

        for resposta in ao_mesmo_tempo((lote, TOKEN), (lote[::-1], TOKEN)):
            conferir(resposta, aceitos=lote)

        assert Registro.objects.filter(registrado_em=em).count() == len(alunos)
        assert linhas(RegistroIncerto) == []


@pytest.mark.parametrize("incerta", [False, True], ids=["chega-certo", "chega-incerto"])
def test_ca02_incerto_resolvido_durante_o_envio_e_recusado(terminal, turma, incerta):
    aluno = criar_aluno(turma)
    guardado = incerto_guardado(aluno, terminal)
    enviado = registro(aluno, MEIO_DIA + MINUTO, id=str(guardado.pk), data_incerta=incerta)

    resposta = enviar_durante(lambda: resolver("descartado"), enviado)

    conferir(resposta, recusados={enviado["id"]: INCERTO_RESOLVIDO})
    assert linhas() == []
    lido = RegistroIncerto.objects.get()
    assert (lido.registrado_em, lido.resultado) == (MEIO_DIA, "descartado")


# O terminal muda durante o envio


@pytest.mark.parametrize(
    "mudanca",
    [{"resumo_do_token": ""}, {"resumo_do_token": resumo(OUTRO_TOKEN)}, {"ativo": False}],
    ids=["revogado", "trocado", "inativado"],
)
def test_ca07_token_que_deixa_de_valer_durante_o_envio_responde_401(
    terminal, turma, mudanca
):
    aluno = criar_aluno(turma)
    lote = [
        registro(aluno),
        registro(aluno, data_incerta=True),
        registro(aluno, refeicao="lanche"),
    ]
    [antes] = linhas(Terminal)

    resposta = enviar_durante(
        lambda: Terminal.objects.filter(pk=terminal.pk).update(**mudanca), *lote
    )

    do_json(resposta, 401)
    assert linhas() == linhas(RegistroIncerto) == []
    assert linhas(Terminal) == [{**antes, **mudanca}]


def test_ca04_refeitorio_do_terminal_trocado_durante_o_envio_vale_o_novo(terminal, turma):
    aluno = criar_aluno(turma)
    novo = criar_refeitorio("Refeitório Novo")
    lote = [registro(aluno), registro(aluno, data_incerta=True)]

    resposta = enviar_durante(
        lambda: Terminal.objects.filter(pk=terminal.pk).update(refeitorio=novo), *lote
    )

    conferir(resposta, aceitos=lote)
    assert Registro.objects.get().refeitorio == novo
    assert RegistroIncerto.objects.get().refeitorio == novo
    assert Terminal.objects.get().refeitorio == novo


# Falha no meio


def test_ca06_falha_ao_mudar_de_tabela_deixa_o_registro_num_lugar_so(terminal, turma):
    """Falha em cada gravação, uma por vez, até a mudança passar inteira."""
    aluno = criar_aluno(turma)
    guardado = incerto_guardado(aluno, terminal)
    antes = linhas(RegistroIncerto)
    enviado = registro(aluno, MEIO_DIA + MINUTO, id=str(guardado.pk))
    tabelas = rf"\b({Registro._meta.db_table}|{RegistroIncerto._meta.db_table})\b"

    for alvo in range(1, 50):
        gravacoes = []

        def falhar(execute, sql, params, many, context, alvo=alvo, gravacoes=gravacoes):
            escreve = re.match(r"\s*(INSERT|UPDATE|DELETE|MERGE|WITH)\b", sql, re.IGNORECASE)
            if escreve and re.search(tabelas, sql):
                gravacoes.append(sql)
                if len(gravacoes) == alvo:
                    raise DatabaseError("falha fictícia")
            return execute(sql, params, many, context)

        with connection.execute_wrapper(falhar):
            resposta = enviar(enviado)
        if len(gravacoes) < alvo:
            break
        do_json(resposta, 500)
        assert linhas() == []
        assert linhas(RegistroIncerto) == antes

    assert alvo > 1, "nenhuma gravação foi interrompida"
    conferir(resposta, aceitos=[enviado])
    assert Registro.objects.get().pk == guardado.pk
    assert linhas(RegistroIncerto) == []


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
