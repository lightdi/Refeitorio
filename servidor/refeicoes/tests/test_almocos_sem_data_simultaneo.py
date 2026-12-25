"""Spec 028: resolver ao mesmo tempo que outra pessoa ou que o terminal envia.

Com transações e conexões de verdade. Todos os dados são fictícios.
"""

import re
import threading
import time
import uuid

import pytest
from django.db import DatabaseError, OperationalError, connection, transaction

from contas.tests.test_cadastro_de_usuarios import (
    cliente_de,
    pessoa,
    senhas_rapidas,  # noqa: F401
)
from refeicoes.models import Registro, RegistroIncerto
from test_almocos_sem_data import (
    CERTO,
    ERRADO,
    MINUTO,
    UM_DIA,
    abrir,
    aluno,  # noqa: F401
    cliente,  # noqa: F401
    confere_aviso,
    confirmar,
    contagens,
    deu_certo,
    guardar_grupo,
    grupo_com,
    incerto,
    mensagem,
    no_dia,
    o_grupo,
    outro_terminal,  # noqa: F401
    pedir,
    quem,  # noqa: F401
    relogio,  # noqa: F401
    resultados,
    terminal,  # noqa: F401
    tudo,
    turma,  # noqa: F401
)
from test_receber_registros import (
    INCERTO_RESOLVIDO,
    OUTRO_TOKEN,
    TOKEN,
    alunos_ficticios,
    conferir,
    do_json,
    enviar,
    gravado,
    linhas,
    registro,
)
from test_receber_simultaneo import grupos_de_volta  # noqa: F401

pytestmark = pytest.mark.django_db(transaction=True)

PRAZO = 30  # segundos
RODADAS = 6


@pytest.fixture
def segunda(quem):  # noqa: F811
    return cliente_de(pessoa("segunda.pessoa", "Alunos"))


class EmParalelo:
    """Roda a função em outra conexão e guarda a resposta, o erro e os impasses."""

    def __init__(self, funcao, largada=None):
        self.funcao, self.largada = funcao, largada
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
                self.resposta = self.funcao()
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
        assert not self.linha.is_alive(), "ficou preso"
        assert self.erro is None, repr(self.erro)
        assert self.disputas == [], "a ordem das travas não é a do spec 022"
        return self.resposta


def ao_mesmo_tempo(*funcoes):
    largada = threading.Barrier(len(funcoes))
    abertos = [EmParalelo(funcao, largada) for funcao in funcoes]
    return [aberto.fim() for aberto in abertos]


def durante(mudar, funcao, depois=lambda: None):
    """Roda a função enquanto `mudar` já gravou e ainda não confirmou.

    `depois` grava mais, na mesma transação, quando a função já está esperando.

    A confirmação só vem quando a função terminou ou está parada nesta transação.
    """
    with transaction.atomic(), connection.cursor() as cursor:
        mudar()
        aberto = EmParalelo(funcao)
        limite = time.monotonic() + PRAZO
        esperando = False
        while aberto.linha.is_alive() and not esperando:
            assert time.monotonic() < limite, "não terminou nem ficou esperando"
            cursor.execute(
                "SELECT EXISTS (SELECT 1 FROM pg_locks WHERE NOT granted"
                " AND pg_backend_pid() = ANY(pg_blocking_pids(pid)))"
            )
            esperando = cursor.fetchone()[0]
            time.sleep(0.01)
        depois()
    return aberto.fim()


def limpar():
    Registro.objects.all().delete()
    RegistroIncerto.objects.all().delete()


# CA-03: duas pessoas


@pytest.mark.parametrize("da_segunda", [CERTO - UM_DIA, None], ids=["informa", "descarta"])
def test_ca03_duas_pessoas_no_mesmo_grupo_so_a_primeira_vale(
    cliente, segunda, terminal, turma, da_segunda  # noqa: F811
):
    alunos = alunos_ficticios(turma, 60)
    for _ in range(RODADAS):
        limpar()
        guardar_grupo(alunos, terminal)
        uma = pedir(cliente, o_grupo(cliente), CERTO)
        outra = pedir(segunda, o_grupo(segunda), da_segunda)

        respostas = ao_mesmo_tempo(
            lambda uma=uma: confirmar(cliente, uma),
            lambda outra=outra: confirmar(segunda, outra),
        )

        venceram = [deu_certo(resposta) for resposta in respostas]
        assert sorted(venceram) == [False, True]
        confere_aviso(respostas[venceram.index(False)])
        dia = CERTO if venceram[0] else da_segunda
        login = "pessoa.alunos" if venceram[0] else "segunda.pessoa"
        assert set(
            RegistroIncerto.objects.values_list("resultado", "resolvido_por__username")
        ) == {("aceito" if dia else "descartado", login)}
        assert Registro.objects.count() == (60 if dia else 0)
        assert Registro.objects.filter(data=dia).count() == Registro.objects.count()


def test_ca03_segunda_pessoa_confirma_enquanto_a_primeira_grava(
    cliente, segunda, terminal, turma  # noqa: F811
):
    guardar_grupo(alunos_ficticios(turma, 3), terminal)
    uma = pedir(cliente, o_grupo(cliente), CERTO)
    outra = pedir(segunda, o_grupo(segunda), CERTO - UM_DIA)

    resposta = durante(
        lambda: confirmar(cliente, uma), lambda: confirmar(segunda, outra)
    )

    confere_aviso(resposta)
    assert set(Registro.objects.values_list("data", flat=True)) == {CERTO}
    assert Registro.objects.count() == 3
    assert set(
        RegistroIncerto.objects.values_list("resultado", "resolvido_por__username")
    ) == {("aceito", "pessoa.alunos")}


def test_ca02_dois_grupos_com_os_mesmos_alunos_levados_ao_mesmo_dia(
    cliente, segunda, terminal, outro_terminal, turma  # noqa: F811
):
    """Cada aluno conta uma vez, e os dois grupos ficam resolvidos por inteiro."""
    alunos = alunos_ficticios(turma, 61)
    for _ in range(RODADAS):
        limpar()
        guardar_grupo(alunos, terminal)
        # Os mesmos alunos ao contrário, menos um, para a tela distinguir os grupos.
        guardar_grupo(alunos[:0:-1], outro_terminal)
        uma = pedir(cliente, grupo_com(abrir(cliente), 61), CERTO)
        outra = pedir(segunda, grupo_com(abrir(segunda), 60), CERTO)

        ao_mesmo_tempo(
            lambda uma=uma: confirmar(cliente, uma),
            lambda outra=outra: confirmar(segunda, outra),
        )

        aceitos = {pk for pk, r in resultados().items() if r == "aceito"}
        assert {r["id"] for r in linhas()} == aceitos
        assert Registro.objects.filter(data=CERTO).count() == len(alunos)
        assert sorted(resultados().values()) == ["aceito"] * 61 + ["repetido"] * 60


# Enquanto o terminal envia o mesmo aluno


def test_ca02_registro_do_dia_chega_durante_a_confirmacao(
    cliente, terminal, outro_terminal, turma  # noqa: F811
):
    alunos = alunos_ficticios(turma, 5)
    guardados = guardar_grupo(alunos, terminal)
    segundo = pedir(cliente, o_grupo(cliente), CERTO)
    chegou = no_dia(CERTO, ERRADO - MINUTO)

    resposta = durante(
        lambda: [gravado(a, outro_terminal, chegou, vai_comer=False) for a in alunos[:2]],
        lambda: confirmar(cliente, segundo),
    )

    assert deu_certo(resposta)
    assert {3, 2} <= contagens(mensagem(resposta))
    assert resultados() == {
        g.pk: "repetido" if n < 2 else "aceito" for n, g in enumerate(guardados)
    }
    for n, aluno in enumerate(alunos):  # noqa: F811
        lido = Registro.objects.get(aluno=aluno)
        if n < 2:
            assert (lido.registrado_em, lido.vai_comer) == (chegou, False)
        else:
            assert lido.pk == guardados[n].pk


@pytest.mark.parametrize("de_quem", ["mesmo-terminal", "outro-terminal"])
def test_ca02_terminal_envia_os_mesmos_alunos_ao_mesmo_tempo(
    cliente, terminal, outro_terminal, turma, de_quem  # noqa: F811
):
    token = TOKEN if de_quem == "mesmo-terminal" else OUTRO_TOKEN
    alunos = alunos_ficticios(turma, 100)
    for _ in range(RODADAS):
        limpar()
        guardados = guardar_grupo(alunos, terminal)
        segundo = pedir(cliente, o_grupo(cliente), CERTO)
        # Mais antigos que os do grupo: depois de resolvido, eles não tomam o lugar.
        lote = [registro(a, no_dia(CERTO, ERRADO - MINUTO)) for a in alunos]

        _, resposta = ao_mesmo_tempo(
            lambda segundo=segundo: confirmar(cliente, segundo),
            lambda lote=lote: enviar(*lote[::-1], token=token),
        )

        conferir(resposta, aceitos=lote)
        no_banco = {r["aluno_id"]: str(r["id"]) for r in linhas()}
        assert len(linhas()) == len(no_banco) == len(alunos)
        for guardado, enviado in zip(guardados, lote, strict=True):
            vale = {"aceito": str(guardado.pk), "repetido": enviado["id"]}
            assert no_banco[guardado.aluno_id] == vale[resultados_de(guardado)]


def resultados_de(guardado):
    return RegistroIncerto.objects.get(pk=guardado.pk).resultado


def test_ca02_id_gravado_em_outro_dia_durante_a_confirmacao_vira_repetido(
    cliente, terminal, turma  # noqa: F811
):
    """O `id` existe em `Registro` depois da gravação, mas não foi ela que o criou.

    A API não chega aqui, porque espera a trava do incerto. O teste grava direto no banco.
    """
    alunos = alunos_ficticios(turma, 3)
    guardados = guardar_grupo(alunos, terminal)
    segundo = pedir(cliente, o_grupo(cliente), CERTO)
    outro_dia = no_dia(CERTO - UM_DIA, ERRADO)

    resposta = durante(
        lambda: gravado(alunos[0], terminal, outro_dia, id=guardados[0].pk),
        lambda: confirmar(cliente, segundo),
    )

    assert deu_certo(resposta)
    assert {2, 1} <= contagens(mensagem(resposta))
    assert resultados() == {
        g.pk: "aceito" if n else "repetido" for n, g in enumerate(guardados)
    }
    assert Registro.objects.get(aluno=alunos[0]).registrado_em == outro_dia
    assert Registro.objects.filter(data=CERTO).count() == 2


def test_ca02_grava_na_ordem_da_chave_como_o_022(
    cliente, terminal, outro_terminal, turma  # noqa: F811
):
    """O outro envio grava o primeiro aluno e, com a confirmação esperando, os demais.

    Se a confirmação já tivesse gravado algum deles, um esperaria pelo outro.
    """
    alunos = alunos_ficticios(turma, 8)
    for n, aluno in enumerate(alunos):  # noqa: F811
        # O `id`, a chegada e a hora vão na ordem contrária à da matrícula.
        incerto(
            aluno, terminal, ERRADO - MINUTO * n, id=uuid.UUID(int=100 - n),
            recebido_em=ERRADO - MINUTO * n,
        )
    segundo = pedir(cliente, o_grupo(cliente), CERTO)
    em = no_dia(CERTO, ERRADO + MINUTO)

    durante(
        lambda: gravado(alunos[0], outro_terminal, em),
        lambda: confirmar(cliente, segundo),
        lambda: [gravado(aluno, outro_terminal, em) for aluno in alunos[1:]],
    )

    assert {r["registrado_em"] for r in linhas()} == {em}
    assert len(linhas()) == len(alunos)
    assert set(resultados().values()) == {"repetido"}


# Enquanto o terminal envia o mesmo incerto


def test_ca04_terminal_corrige_os_mesmos_incertos_ao_mesmo_tempo(
    cliente, terminal, turma  # noqa: F811
):
    """Quem chegar primeiro vale. Nenhum almoço some nem conta duas vezes."""
    alunos = alunos_ficticios(turma, 100)
    corrigido = no_dia(CERTO - UM_DIA, ERRADO)
    for _ in range(RODADAS):
        limpar()
        guardados = guardar_grupo(alunos, terminal)
        segundo = pedir(cliente, o_grupo(cliente), CERTO)
        lote = [registro(g.aluno, corrigido, id=str(g.pk)) for g in guardados]

        _, resposta = ao_mesmo_tempo(
            lambda segundo=segundo: confirmar(cliente, segundo),
            lambda lote=lote: enviar(*lote[::-1]),
        )

        lido = do_json(resposta)
        recusados = {r["id"]: r["motivo"] for r in lido["recusados"]}
        dias = {str(r["id"]): r["data"] for r in linhas()}
        assert dias.keys() == {str(g.pk) for g in guardados}
        for pk, resultado in resultados().items():
            assert (resultado, dias[str(pk)]) == ("aceito", CERTO)
            assert recusados.pop(str(pk)) == INCERTO_RESOLVIDO
        assert recusados == {}
        for id_aceito in lido["aceitos"]:
            assert dias[id_aceito] == CERTO - UM_DIA
        assert len(lido["aceitos"]) + len(resultados()) == len(alunos)


@pytest.mark.parametrize("dia", [CERTO, None], ids=["informar", "descartar"])
def test_ca04_confirma_enquanto_o_terminal_corrige_o_incerto(
    cliente, terminal, turma, dia  # noqa: F811
):
    parado, mudou = alunos_ficticios(turma, 2)
    fica, guardado = incerto(parado, terminal), incerto(mudou, terminal)
    segundo = pedir(cliente, o_grupo(cliente), dia)
    corrigido = no_dia(CERTO - UM_DIA, ERRADO)
    enviado = registro(mudou, corrigido, id=str(guardado.pk))

    durante(
        lambda: conferir(enviar(enviado), aceitos=[enviado]),
        lambda: confirmar(cliente, segundo),
    )

    assert resultados() == {fica.pk: "aceito" if dia else "descartado"}
    assert Registro.objects.get(aluno=mudou).registrado_em == corrigido
    assert Registro.objects.count() == (2 if dia else 1)


@pytest.mark.parametrize("dia", [CERTO, None], ids=["informar", "descartar"])
def test_ca04_confirma_enquanto_o_terminal_troca_o_incerto_por_cancelamento(
    cliente, terminal, turma, dia  # noqa: F811
):
    parado, mudou = alunos_ficticios(turma, 2)
    fica, guardado = incerto(parado, terminal), incerto(mudou, terminal)
    segundo = pedir(cliente, o_grupo(cliente), dia)
    em = ERRADO + MINUTO
    enviado = registro(
        mudou, em, id=str(guardado.pk), data_incerta=True, vai_comer=False
    )

    durante(
        lambda: conferir(enviar(enviado), aceitos=[enviado]),
        lambda: confirmar(cliente, segundo),
    )

    assert resultados() == {fica.pk: "aceito" if dia else "descartado", guardado.pk: ""}
    assert not Registro.objects.filter(aluno=mudou).exists()
    assert RegistroIncerto.objects.get(pk=guardado.pk).vai_comer is False


@pytest.mark.parametrize("mudou", [True, False], ids=["outra-hora", "mesma-hora"])
def test_ca04_terminal_envia_o_incerto_enquanto_a_pessoa_confirma(
    cliente, terminal, aluno, mudou  # noqa: F811
):
    guardado = incerto(aluno, terminal)
    segundo = pedir(cliente, o_grupo(cliente), CERTO)
    em = no_dia(CERTO - UM_DIA, ERRADO) if mudou else ERRADO
    enviado = registro(aluno, em, id=str(guardado.pk), data_incerta=not mudou)

    resposta = durante(lambda: confirmar(cliente, segundo), lambda: enviar(enviado))

    if mudou:
        conferir(resposta, recusados={enviado["id"]: INCERTO_RESOLVIDO})
    else:
        conferir(resposta, aceitos=[enviado])
    lido = Registro.objects.get()
    assert (lido.pk, lido.registrado_em) == (guardado.pk, no_dia(CERTO, ERRADO))
    assert resultados() == {guardado.pk: "aceito"}


# Falha no meio


@pytest.mark.parametrize("dia", [CERTO, None], ids=["informar", "descartar"])
def test_ca01_falha_no_meio_nao_resolve_so_parte(cliente, terminal, turma, dia):  # noqa: F811
    """Falha em cada gravação, uma por vez, até a mudança passar inteira."""
    alunos = alunos_ficticios(turma, 3)
    guardar_grupo(alunos, terminal)
    gravado(alunos[0], terminal, no_dia(CERTO, ERRADO))
    segundo = pedir(cliente, o_grupo(cliente), dia)
    antes = tudo()
    tabelas = rf"\b({Registro._meta.db_table}|{RegistroIncerto._meta.db_table})\b"
    cliente.raise_request_exception = False

    for alvo in range(1, 50):
        gravacoes = []

        def falhar(execute, sql, params, many, context, alvo=alvo, gravacoes=gravacoes):
            escreve = re.match(r"\s*(INSERT|UPDATE|DELETE|MERGE|WITH)\b", sql, re.IGNORECASE)
            if escreve and re.search(tabelas, sql):
                gravacoes.append(sql)
                if len(gravacoes) == alvo:
                    raise DatabaseError("falha fictícia")
            return execute(sql, params, many, context)

        campos = {**segundo.campos, "acao": "confirmar"}
        with connection.execute_wrapper(falhar):
            resposta = cliente.post(segundo.rota, campos)
        if len(gravacoes) < alvo:
            break
        assert resposta.status_code == 500
        assert tudo() == antes

    assert alvo > 1, "nenhuma gravação foi interrompida"
    assert resposta.status_code == 302
    assert "" not in resultados().values()
    assert Registro.objects.count() == (3 if dia else 1)
