"""Testes do spec 034: a tela sabe se a última tentativa de sincronizar deu certo.

A cor e o texto (CA-04 e CA-05) são conferidos no navegador. Aqui a rotina fala com um
servidor falso, e o resultado é lido no cabeçalho da tela. Os dados são inventados.
"""

from datetime import datetime, timedelta

import pytest

from apoio_sincronizar import (  # noqa: F401 (as fixtures são usadas pelo nome)
    caminho,
    ciclo,
    configuracao,
    criar_servidor,
    fotos,
    iniciar_ciclo,
    pacote,
    pendentes,
    rede,
    registro_do_log,
    responder_erro,
    semear,
    servidor,
    sudo,
)
from test_registro_do_aluno import executar

CABECALHO = "X-Ultima-Tentativa"


@pytest.fixture
def ver_tela(configuracao):  # noqa: F811
    """Pede a tela por GET e por HEAD, confere que dizem o mesmo e devolve os cabeçalhos."""
    from refeitorio_terminal import criar_app

    cliente = criar_app(configuracao).test_client()

    def ver():
        inteira, conferencia = cliente.get("/"), cliente.head("/")
        assert (inteira.status_code, conferencia.status_code) == (200, 200)
        assert inteira.headers.get(CABECALHO) == conferencia.headers.get(CABECALHO)
        return conferencia.headers

    return ver


def test_ca01_a_tela_diz_se_a_ultima_tentativa_deu_certo(
    servidor, ciclo, ver_tela  # noqa: F811
):
    servidor.publicar(pacote())
    primeira = servidor.agora
    assert ciclo() is True
    certa = ver_tela()
    assert certa.get(CABECALHO) == "ok"
    assert certa["X-Dados"] == servidor.versao

    # A resposta com erro traz outra hora e outra versão, que não podem valer.
    servidor.agora = primeira + timedelta(seconds=5)
    servidor.falhas = [responder_erro(500)]
    assert ciclo() is False
    falha = ver_tela()
    assert falha.get(CABECALHO) == "falhou"
    assert falha["X-Dados"] == certa["X-Dados"]

    assert ciclo() is True
    assert ver_tela().get(CABECALHO) == "ok"

    # Por último, porque o cabeçalho é do spec 033.
    assert datetime.fromisoformat(certa["X-Atualizado-Em"]) == primeira
    assert falha["X-Atualizado-Em"] == certa["X-Atualizado-Em"]


@pytest.mark.parametrize(
    "linhas",
    [[], [None], [""], ["talvez"], ["OK"], ["ok\n"]],
    ids=["nunca", "nulo", "vazio", "outro", "maiusculas", "quebra-de-linha"],
)
def test_ca02_sem_resultado_conhecido_vem_vazio_e_a_tela_abre(
    caminho, ver_tela, linhas  # noqa: F811
):
    for valor in linhas:
        executar(
            caminho,
            "INSERT INTO configuracao (chave, valor) VALUES ('ultima_tentativa', ?)",
            (valor,),
        )

    assert ver_tela().get(CABECALHO) == ""


def test_ca03_resultado_que_nao_pode_ser_gravado_nao_atrapalha_a_rotina(
    caminho, servidor, ciclo, ver_tela  # noqa: F811
):
    ids = set(semear(caminho, 3))
    # O banco recusa só esta chave: o resto da rotina grava normalmente.
    executar(
        caminho,
        "CREATE TRIGGER impedir BEFORE INSERT ON configuracao "
        "WHEN NEW.chave = 'ultima_tentativa' "
        "BEGIN SELECT RAISE(ABORT, 'impedido no teste'); END",
    )
    servidor.falhas = [responder_erro(500)]

    assert ciclo() is False
    assert pendentes(caminho) == ids

    # O que dá certo também continua dando certo.
    assert ciclo() is True
    assert pendentes(caminho) == set()

    # Sem o impedimento, a falha seguinte é gravada: era mesmo ele que a barrava.
    executar(caminho, "DROP TRIGGER impedir")
    servidor.falhas = [responder_erro(500)]
    assert ciclo() is False
    assert ver_tela().get(CABECALHO) == "falhou"
