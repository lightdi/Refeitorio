"""Testes do spec 034: a tela sabe se a última tentativa de sincronizar deu certo.

A cor e o texto (CA-04 e CA-05) são conferidos no navegador. Aqui a rotina fala com um
servidor falso, e o resultado é lido no cabeçalho da tela. Os dados são inventados.
"""

import sqlite3
from contextlib import closing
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


def estragar_raiz(caminho, tabela):  # noqa: F811
    """Estraga a página raiz da tabela, com o banco inteiro já fora do WAL."""
    with closing(sqlite3.connect(caminho, isolation_level=None)) as conexao:
        assert conexao.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()[0] == 0
        ((raiz,),) = conexao.execute(
            "SELECT rootpage FROM sqlite_master WHERE type = 'table' AND name = ?",
            (tabela,),
        )
        ((tamanho,),) = conexao.execute("PRAGMA page_size")
    with open(caminho, "r+b") as arquivo:
        arquivo.seek((raiz - 1) * tamanho)
        arquivo.write(b"\xa5" * tamanho)


def ler_bytes(caminho):  # noqa: F811
    """O arquivo e o WAL, sem abrir o banco: o que ficasse só no WAL também é mudança."""
    wal = caminho.with_name(caminho.name + "-wal")
    return caminho.read_bytes(), wal.read_bytes() if wal.exists() else b""


@pytest.mark.parametrize("tabela", ["registro", "aluno"])
def test_ca06_falha_nao_escreve_no_banco_que_se_corrompeu_depois(
    caminho, servidor, ciclo, tabela  # noqa: F811
):
    # Já sincronizou: a tabela da rotina existe, e o resultado guardado é outro.
    assert ciclo() is True
    semear(caminho, 3)
    estragar_raiz(caminho, tabela)
    antes = ler_bytes(caminho)
    servidor.parar()

    assert ciclo() is False

    # Sem comparar direto no `assert`, que mostraria o arquivo inteiro.
    mudou = ler_bytes(caminho) != antes
    assert not mudou, "a rotina escreveu num banco corrompido"
