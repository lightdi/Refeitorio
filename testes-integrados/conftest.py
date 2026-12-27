import signal
import socket
from itertools import islice
from types import SimpleNamespace

import pytest
from apoio import PROJETO, SEMENTE, Servidor, Terminal, esperar


def pytest_report_header():
    return f"semente: {SEMENTE} (para trocar: SEMENTE=n)"


@pytest.fixture(scope="session")
def montagem(tmp_path_factory):
    # Encerrar o roteiro também passa pela limpeza do fim.
    signal.signal(signal.SIGTERM, signal.default_int_handler)
    # Some com o processo. Sem ela, um segundo roteiro apagaria o servidor do primeiro.
    trava = socket.socket(socket.AF_UNIX)
    try:
        trava.bind(f"\0{PROJETO}")
    except OSError:
        pytest.exit("Já há um roteiro rodando nesta máquina.", returncode=1)
    servidor = Servidor()
    terminais = []
    try:
        servidor.apagar()  # sobra de um roteiro morto à força
        servidor.subir("--build")
        dados = servidor.preparar()
        for nome, token in dados["tokens"].items():
            terminais.append(
                Terminal(nome, token, servidor, tmp_path_factory.mktemp("terminal"))
            )
        fila = iter(dados["alunos"])
        yield SimpleNamespace(
            servidor=servidor,
            sede=terminais[0],
            sao_goncalo=terminais[1],
            terminais=terminais,
            dados=dados,
            # Cada cenário usa alunos só seus: há um almoço por aluno no dia.
            novos_alunos=lambda quantos: list(islice(fila, quantos)),
        )
    finally:
        for terminal in terminais:
            terminal.matar("tela", "rotina")
        servidor.apagar()
        trava.close()


@pytest.fixture
def cena(montagem):
    """Tudo ligado, com a rede boa e os alunos já nos terminais."""
    for terminal in montagem.terminais:
        terminal.rede.normalizar()
        terminal.ligar()
        esperar(terminal.alunos, f"alunos no terminal {terminal.refeitorio}")
    return montagem
