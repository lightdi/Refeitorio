"""Spec 023: cadastro que muda durante a montagem do pacote, e falha ao montá-lo.

Com transações de verdade e dados fictícios.
"""

import logging
import re
import threading

import pytest
from django.db import OperationalError, connection, transaction

from cadastros.models import Aluno, Curso, Turma
from refeicoes.models import Registro, RegistroIncerto, Terminal
from test_pacote_de_dados import (  # noqa: F401 - as fixtures valem para este arquivo
    acertar_relogio,
    base,
    conferir_formato,
    pacote,
    receber,
    sem_ordem,
    sincronizar,
    terminal,
)
from test_receber_registros import (
    MATRICULA_DESCONHECIDA,
    MEIO_DIA,
    TOKEN,
    conferir,
    do_json,
    ids,
    linhas,
    registro,
)
from test_receber_simultaneo import PRAZO, grupos_de_volta  # noqa: F401

pytestmark = pytest.mark.django_db(transaction=True)


# Cadastro alterado durante a montagem


def em_outra_conexao(mudar):
    """Roda e confirma `mudar`. Falso se a montagem travou o cadastro e ele teve de esperar."""
    resultado = []

    def rodar():
        try:
            with transaction.atomic(), connection.cursor() as cursor:
                cursor.execute("SET LOCAL lock_timeout = '500ms'")
                mudar()
            resultado.append(True)
        except OperationalError as erro:
            travou = type(erro.__cause__).__name__ == "LockNotAvailable"
            resultado.append(False if travou else erro)
        except Exception as erro:  # noqa: BLE001 - conferido abaixo, fora da thread
            resultado.append(erro)
        finally:
            connection.close()

    linha = threading.Thread(target=rodar, daemon=True)
    linha.start()
    linha.join(PRAZO)
    assert resultado in ([True], [False]), f"a alteração falhou: {resultado}"
    return resultado[0]


def receber_mudando(mudar, na_consulta):
    """Recebe o pacote com `mudar` confirmado logo antes da consulta de número `na_consulta`.

    Devolve a versão, os dados, se mudou e se a montagem teve tantas consultas.
    """
    consultas, mudou = [], []

    def interromper(execute, sql, params, many, context):
        consultas.append(sql)
        if len(consultas) == na_consulta:
            mudou.append(em_outra_conexao(mudar))
        return execute(sql, params, many, context)

    with connection.execute_wrapper(interromper):
        versao, dados = pacote()
    return versao, dados, mudou == [True], bool(mudou)


def so_uma_turma(turma):
    """O pacote quando só `turma` está ativa, com o aluno do teste nela."""
    return {
        "cursos": [{"id": turma.curso_id, "nome": turma.curso.nome}],
        "turmas": [
            {"id": turma.pk, "curso_id": turma.curso_id, "nome": turma.nome, "ordem": 0}
        ],
        "alunos": [
            {"matricula": "00123", "nome": "Aluno Exemplo Almeida", "turma_id": turma.pk}
        ],
        "cardapios": [],
    }


def turma_nova(numero, ativa):
    curso = Curso.objects.create(nome=f"Curso {numero}", ativo=ativa)
    return Turma.objects.create(curso=curso, nome=f"Turma {numero}", ativa=ativa)


def trocar(antiga, nova):
    """O aluno muda de turma, e a antiga fica inativa com o curso dela."""
    Curso.objects.filter(pk=nova.curso_id).update(ativo=True)
    Turma.objects.filter(pk=nova.pk).update(ativa=True)
    Aluno.objects.update(turma=nova)
    Turma.objects.filter(pk=antiga.pk).update(ativa=False)
    Curso.objects.filter(pk=antiga.curso_id).update(ativo=False)


def test_contrato_cadastro_mudado_em_cada_ponto_mantem_o_pacote_coerente():
    """Aluno sempre ativo e sempre em turma ativa: em nenhum instante ele pode faltar."""
    antiga = turma_nova(0, ativa=True)
    Aluno.objects.create(matricula="00123", nome="Aluno Exemplo Almeida", turma=antiga)
    pontos = 0
    for ponto in range(1, 100):
        nova = turma_nova(ponto, ativa=False)

        def mudar(antiga=antiga, nova=nova):
            trocar(antiga, nova)

        versao, dados, mudou, chegou = receber_mudando(mudar, ponto)
        if not chegou:
            break
        pontos += mudou
        turmas = {t["id"]: t for t in dados["turmas"]}
        assert {a["turma_id"] for a in dados["alunos"]} <= set(turmas), ponto
        assert {t["curso_id"] for t in turmas.values()} <= {c["id"] for c in dados["cursos"]}
        assert dados in (so_uma_turma(antiga), so_uma_turma(nova)), ponto

        # A versão é a do pacote que saiu: a mudança que ficou de fora vem na próxima.
        _, seguinte = receber(versao)
        atual = so_uma_turma(nova if mudou else antiga)
        assert (dados if seguinte is None else seguinte) == atual, ponto
        if not mudou:
            mudar()
        antiga = nova

    assert not chegou, "a montagem tem consultas demais"
    assert pontos, "nada mudou durante a montagem"


# Falha ao montar


CONSULTAS = {
    "cursos": r"\bcadastros_curso\b",
    # Só a montagem lê o nome: o recebimento confere a matrícula na mesma tabela.
    "alunos": r"(?s)\bnome\b.*\bFROM\b.*\bcadastros_aluno\b",
    "cardapios": r"\bcardapios_cardapio\b",
    "itens": r"\bcardapios_item\b",
}
ERRO_COM_NOME = "falha ficticia (matricula)=(00123), Aluno Exemplo Almeida"


def sincronizar_com_falha(parte, *registros, versao=None, no_banco=True):
    """A consulta daquela parte do pacote falha, e a transação em que estiver é perdida."""
    falhas = []

    def falhar(execute, sql, params, many, context):
        if re.search(CONSULTAS[parte], sql):
            falhas.append(sql)
            if not no_banco:
                raise RuntimeError(ERRO_COM_NOME)
            sql = f"DO $$ BEGIN RAISE EXCEPTION '{ERRO_COM_NOME}'; END $$"
            return execute(sql, None, False, context)
        return execute(sql, params, many, context)

    with connection.execute_wrapper(falhar):
        resposta = sincronizar(versao, *registros)
    assert falhas, "a montagem não passou pela falha"
    return resposta


@pytest.mark.parametrize("no_banco", [True, False], ids=["erro-do-banco", "outro-erro"])
@pytest.mark.parametrize("parte", CONSULTAS)
def test_contrato_falha_ao_montar_nao_perde_os_registros(base, parte, no_banco):  # noqa: F811
    enviada, _ = pacote()
    Aluno.objects.filter(pk="B-7").update(nome="Aluna Exemplo Borges")  # há o que receber
    certo, incerto = registro(base.aluno), registro(base.bia, data_incerta=True)
    ruim = registro(base.aluno, matricula="99999")

    resposta = sincronizar_com_falha(
        parte, certo, incerto, ruim, versao=enviada, no_banco=no_banco
    )

    lido = conferir(
        resposta, aceitos=[certo, incerto], recusados={ruim["id"]: MATRICULA_DESCONHECIDA}
    )
    assert set(lido) == {"agora", "aceitos", "recusados", "versao_dados", "dados"}
    assert (lido["versao_dados"], lido["dados"]) == (enviada, None)
    assert {str(r["id"]) for r in linhas(Registro)} == ids(certo)
    assert {str(r["id"]) for r in linhas(RegistroIncerto)} == ids(incerto)
    contato = Terminal.objects.get()
    assert (contato.ultima_sincronizacao, contato.recusados) == (MEIO_DIA, 1)

    # No próximo ciclo, com a mesma versão, os dados chegam.
    nova, dados = pacote(enviada)
    assert nova != enviada
    assert "Aluna Exemplo Borges" in {a["nome"] for a in dados["alunos"]}


@pytest.mark.parametrize("enviada", [None, "versao-antiga"], ids=["nula", "desconhecida"])
def test_contrato_falha_ao_montar_devolve_a_versao_enviada(base, enviada):  # noqa: F811
    lido = do_json(sincronizar_com_falha("cardapios", versao=enviada))

    assert (lido["versao_dados"], lido["dados"]) == (enviada, None)


@pytest.mark.parametrize("no_banco", [True, False], ids=["erro-do-banco", "outro-erro"])
def test_contrato_falha_ao_montar_nao_leva_dado_pessoal_ao_log(
    base, caplog, capfd, no_banco  # noqa: F811
):
    caplog.set_level(logging.DEBUG)
    caplog.set_level(logging.DEBUG, logger="django")

    resposta = sincronizar_com_falha("alunos", registro(base.aluno), no_banco=no_banco)

    do_json(resposta)
    saida = caplog.text + "".join(capfd.readouterr()) + resposta.content.decode()
    assert not [s for s in ("00123", "Aluno Exemplo", TOKEN) if s in saida]


@pytest.mark.parametrize(
    "enviada", [123, True, ["versao-antiga"], {"versao": "antiga"}], ids=repr
)
def test_contrato_falha_ao_montar_com_versao_de_tipo_errado_devolve_nula(
    base, enviada  # noqa: F811
):
    lido = do_json(sincronizar_com_falha("cardapios", versao=enviada))

    assert (lido["versao_dados"], lido["dados"]) == (None, None)


@pytest.mark.parametrize(
    ("no_banco", "tipo"),
    [(True, "RaiseException"), (False, "RuntimeError")],
    ids=["erro-do-banco", "outro-erro"],
)
def test_contrato_falha_ao_montar_e_anotada_no_log_sem_dado_pessoal(
    base, caplog, no_banco, tipo  # noqa: F811
):
    """A resposta é 200: sem o log, ninguém saberia que o terminal parou de receber dados."""
    do_json(sincronizar_com_falha("alunos", registro(base.aluno), no_banco=no_banco))

    [erro] = [r for r in caplog.records if r.levelno >= logging.ERROR]
    assert tipo in erro.getMessage()
    assert not [s for s in ("00123", "Aluno Exemplo", TOKEN) if s in caplog.text]
