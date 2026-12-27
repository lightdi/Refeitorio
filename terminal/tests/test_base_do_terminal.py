"""Testes do spec 005: base do terminal.

`banco` é importado dentro de cada teste, para cada critério falhar por si.
"""

import errno
import http.client
import json
import os
import random
import signal
import socket
import subprocess
import sys
import time
from contextlib import closing
from pathlib import Path

import pytest

PASTA_TERMINAL = Path(__file__).resolve().parents[1]
PRAZO = 10  # segundos


# --- Apoio ---------------------------------------------------------------


def gravar(caminho, chave, valor):
    from refeitorio_terminal import banco

    with closing(banco.conectar(str(caminho))) as conexao:
        conexao.execute(
            "INSERT INTO configuracao (chave, valor) VALUES (?, ?)", (chave, valor)
        )
        conexao.commit()


def ler(caminho):
    from refeitorio_terminal import banco

    with closing(banco.conectar(str(caminho))) as conexao:
        linhas = conexao.execute(
            "SELECT chave, valor FROM configuracao ORDER BY chave"
        ).fetchall()
    return [tuple(linha) for linha in linhas]


def apagar_banco(caminho):
    for sufixo in ("", "-wal", "-shm"):
        Path(f"{caminho}{sufixo}").unlink(missing_ok=True)


def esperar(condicao, processo, registro, o_que):
    """Consulta a condição até o prazo; falha logo se o processo terminar."""
    limite = time.monotonic() + PRAZO
    while time.monotonic() < limite:
        if condicao():
            return
        if processo.poll() is not None:
            pytest.fail(
                f"O processo terminou antes de {o_que} "
                f"(código {processo.returncode}):\n{registro.read_text()}"
            )
        time.sleep(0.05)
    pytest.fail(f"Passou o prazo de {PRAZO} s sem {o_que}:\n{registro.read_text()}")


@pytest.fixture
def abrir_processo(tmp_path):
    """Abre subprocessos do Python e encerra, no fim, só os que abriu."""
    abertos = []

    def abrir(*argumentos, **ambiente):
        registro = tmp_path / f"saida-{len(abertos)}.log"
        with registro.open("w") as saida:
            processo = subprocess.Popen(
                [sys.executable, *argumentos],
                cwd=PASTA_TERMINAL,
                env={**os.environ, **ambiente},
                stdin=subprocess.DEVNULL,
                stdout=saida,
                stderr=subprocess.STDOUT,
            )
        abertos.append(processo)
        return processo, registro

    yield abrir

    for processo in abertos:
        if processo.poll() is None:
            processo.kill()
        processo.wait(timeout=PRAZO)


FAIXA_DO_SISTEMA = Path("/proc/sys/net/ipv4/ip_local_port_range")
_reservas = []  # abertas até o processo de teste terminar


def porta_livre():
    """Porta que nem o sistema nem outro processo de teste vão pegar antes do uso."""
    primeira, ultima = map(int, FAIXA_DO_SISTEMA.read_text().split())
    fora_da_faixa = [*range(10_000, primeira), *range(ultima + 1, 65_536)]
    for porta in random.sample(fora_da_faixa, len(fora_da_faixa)):
        # Nome sem arquivo, do Linux: só um processo o tem, e some junto com ele.
        reserva = socket.socket(socket.AF_UNIX)
        try:
            reserva.bind(f"\0refeitorio-teste-porta-{porta}")
            with socket.socket() as soquete:
                soquete.bind(("127.0.0.1", porta))
        except OSError:
            reserva.close()
            continue
        _reservas.append(reserva)
        return porta
    pytest.fail("Nenhuma porta livre fora da faixa do sistema")


def aceita_conexao(endereco, porta):
    with socket.socket() as soquete:
        soquete.settimeout(1)
        return soquete.connect_ex((endereco, porta)) == 0


def endereco_de_rede():
    """Endereço IPv4 da máquina fora do loopback, ou None.

    `connect` em UDP só escolhe a rota: nenhum pacote é enviado.
    """
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as soquete:
        try:
            soquete.connect(("192.0.2.1", 9))
            endereco = soquete.getsockname()[0]
        except OSError:
            return None
    return None if endereco.startswith(("127.", "0.")) else endereco


@pytest.fixture
def terminal_no_ar(abrir_processo, tmp_path):
    """Sobe `python -m refeitorio_terminal` e devolve a porta."""

    def subir():
        porta = porta_livre()
        processo, registro = abrir_processo(
            "-m",
            "refeitorio_terminal",
            TERMINAL_BANCO=str(tmp_path / "terminal.sqlite3"),
            TERMINAL_PORTA=str(porta),
        )
        esperar(
            lambda: aceita_conexao("127.0.0.1", porta),
            processo,
            registro,
            "responder em 127.0.0.1",
        )
        return porta

    return subir


# --- CA-01: conexão ------------------------------------------------------


def test_ca01_conexao_nova_usa_wal_full_e_chaves_estrangeiras(tmp_path):
    from refeitorio_terminal import banco

    with closing(banco.conectar(str(tmp_path / "novo.sqlite3"))) as conexao:
        assert conexao.execute("PRAGMA journal_mode").fetchone()[0] == "wal"
        assert conexao.execute("PRAGMA synchronous").fetchone()[0] == 2
        assert conexao.execute("PRAGMA foreign_keys").fetchone()[0] == 1


def test_ca01_banco_que_ja_existe_mantem_a_configuracao_da_conexao(tmp_path):
    # synchronous e foreign_keys não ficam no arquivo: valem por conexão.
    from refeitorio_terminal import banco

    caminho = str(tmp_path / "existente.sqlite3")
    banco.conectar(caminho).close()

    with closing(banco.conectar(caminho)) as conexao:
        assert conexao.execute("PRAGMA journal_mode").fetchone()[0] == "wal"
        assert conexao.execute("PRAGMA synchronous").fetchone()[0] == 2
        assert conexao.execute("PRAGMA foreign_keys").fetchone()[0] == 1


def test_ca01_conectar_cria_a_pasta_e_o_arquivo_que_faltam(tmp_path):
    from refeitorio_terminal import banco

    caminho = tmp_path / "pasta" / "que falta" / "novo.sqlite3"

    banco.conectar(str(caminho)).close()

    assert caminho.is_file()


# --- CA-02: preparar -----------------------------------------------------


def test_ca02_preparar_cria_a_tabela_configuracao_vazia(tmp_path):
    from refeitorio_terminal import banco

    caminho = tmp_path / "novo.sqlite3"

    banco.preparar(str(caminho))

    assert ler(caminho) == []


def test_ca02_preparar_de_novo_mantem_o_valor_gravado(tmp_path):
    from refeitorio_terminal import banco

    caminho = tmp_path / "terminal.sqlite3"
    banco.preparar(str(caminho))
    gravar(caminho, "ultimo_curso", "Curso Exemplo")

    banco.preparar(str(caminho))
    banco.preparar(str(caminho))

    assert ler(caminho) == [("ultimo_curso", "Curso Exemplo")]


def test_ca02_criar_app_de_novo_mantem_o_valor_gravado(tmp_path):
    from refeitorio_terminal import criar_app

    caminho = tmp_path / "terminal.sqlite3"
    criar_app({"TERMINAL_BANCO": str(caminho)})
    gravar(caminho, "ultimo_curso", "Curso Exemplo")

    criar_app({"TERMINAL_BANCO": str(caminho)})

    assert ler(caminho) == [("ultimo_curso", "Curso Exemplo")]


# --- Contrato de criar_app -----------------------------------------------


def test_contrato_criar_app_prepara_o_banco_do_ambiente(tmp_path, monkeypatch):
    from refeitorio_terminal import criar_app

    caminho = tmp_path / "ambiente.sqlite3"
    monkeypatch.setenv("TERMINAL_BANCO", str(caminho))

    criar_app()

    assert caminho.is_file()
    assert ler(caminho) == []


def test_contrato_configuracao_vale_mais_que_o_ambiente(tmp_path, monkeypatch):
    from refeitorio_terminal import criar_app

    do_ambiente = tmp_path / "ambiente.sqlite3"
    do_dicionario = tmp_path / "dicionario.sqlite3"
    monkeypatch.setenv("TERMINAL_BANCO", str(do_ambiente))

    criar_app({"TERMINAL_BANCO": str(do_dicionario)})

    assert do_dicionario.is_file()
    assert not do_ambiente.exists()


# --- CA-03: saúde --------------------------------------------------------


def test_ca03_saude_com_banco_no_ar_responde_200_e_ok(tmp_path):
    from refeitorio_terminal import criar_app

    app = criar_app({"TERMINAL_BANCO": str(tmp_path / "terminal.sqlite3")})

    resposta = app.test_client().get("/saude/")

    assert resposta.status_code == 200
    assert resposta.get_json() == {"situacao": "ok"}


def test_ca03_saude_com_banco_inacessivel_responde_503_e_erro(tmp_path):
    # Um diretório no lugar do arquivo bloqueia até o root, ao contrário do chmod.
    from refeitorio_terminal import criar_app

    caminho = tmp_path / "terminal.sqlite3"
    app = criar_app({"TERMINAL_BANCO": str(caminho)})
    apagar_banco(caminho)
    caminho.mkdir()

    resposta = app.test_client().get("/saude/")

    assert resposta.status_code == 503
    assert resposta.get_json() == {"situacao": "erro"}


def test_ca03_saude_com_arquivo_corrompido_responde_503_e_erro(tmp_path):
    from refeitorio_terminal import criar_app

    caminho = tmp_path / "terminal.sqlite3"
    app = criar_app({"TERMINAL_BANCO": str(caminho)})
    apagar_banco(caminho)
    caminho.write_bytes(b"isto nao e um banco SQLite. " * 200)

    resposta = app.test_client().get("/saude/")

    assert resposta.status_code == 503
    assert resposta.get_json() == {"situacao": "erro"}


# --- CA-04: só em 127.0.0.1 ----------------------------------------------


def test_ca04_modulo_responde_em_127_0_0_1_com_waitress(terminal_no_ar):
    porta = terminal_no_ar()

    # http.client não usa o proxy do ambiente.
    with closing(
        http.client.HTTPConnection("127.0.0.1", porta, timeout=PRAZO)
    ) as conexao:
        conexao.request("GET", "/saude/")
        resposta = conexao.getresponse()
        corpo = json.loads(resposta.read())

    assert resposta.status == 200
    assert corpo == {"situacao": "ok"}
    assert "waitress" in resposta.getheader("Server", "").lower()


def test_ca04_modulo_recusa_pelo_endereco_de_rede(terminal_no_ar):
    endereco = endereco_de_rede()
    if endereco is None:
        pytest.skip("A máquina só tem loopback: não há endereço de rede para testar.")
    porta = terminal_no_ar()

    with socket.socket() as soquete:
        soquete.settimeout(PRAZO)
        resultado = soquete.connect_ex((endereco, porta))

    assert resultado == errno.ECONNREFUSED


# --- CA-05: morte à força ------------------------------------------------

GRAVA_E_ESPERA = """
import sys, time
from refeitorio_terminal import banco

caminho, aviso = sys.argv[1:]
banco.preparar(caminho)
conexao = banco.conectar(caminho)
conexao.execute(
    "INSERT INTO configuracao (chave, valor) VALUES (?, ?)", ("prova", "confirmado")
)
conexao.commit()
open(aviso, "w").close()
time.sleep(60)  # segue com a conexão aberta até ser morto
"""


def test_ca05_valor_confirmado_sobrevive_ao_sigkill(abrir_processo, tmp_path):
    caminho = tmp_path / "terminal.sqlite3"
    aviso = tmp_path / "confirmado"
    processo, registro = abrir_processo(
        "-c", GRAVA_E_ESPERA, str(caminho), str(aviso)
    )
    esperar(aviso.exists, processo, registro, "confirmar a gravação")

    processo.send_signal(signal.SIGKILL)
    assert processo.wait(timeout=PRAZO) == -signal.SIGKILL

    assert ler(caminho) == [("prova", "confirmado")]
