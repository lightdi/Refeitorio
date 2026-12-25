"""O servidor no Compose, os terminais e a rede entre eles, que o roteiro corta."""

import json
import os
import secrets
import signal
import socket
import sqlite3
import subprocess
import sys
import threading
import time
import urllib.request
from contextlib import closing
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
PROJETO = "refeitorio-ponta-a-ponta"
SEMENTE = int(os.environ.get("SEMENTE", "31"))
PRAZO = 30  # segundos, em cada espera

# A rotina de verdade, só com as esperas entre os ciclos encurtadas: são de 5 minutos
# depois de uma falha.
ROTINA = (
    "from refeitorio_terminal import sincronizar as s; "
    "s.INTERVALO = 2; s.ESPERA_DO_REGISTRO = 1; s.principal()"
)


def esperar(condicao, o_que, prazo=PRAZO):
    fim = time.monotonic() + prazo
    while not (resultado := condicao()):
        assert time.monotonic() < fim, f"passou de {prazo} s sem: {o_que}"
        time.sleep(0.2)
    return resultado


def porta_livre():
    with closing(socket.create_server(("127.0.0.1", 0))) as soquete:
        return soquete.getsockname()[1]


def pedir(endereco, corpo=None):
    dados = None if corpo is None else json.dumps(corpo).encode()
    pedido = urllib.request.Request(
        endereco, dados, {"Content-Type": "application/json"} if dados else {}
    )
    with urllib.request.urlopen(pedido, timeout=5) as resposta:
        return resposta.read()


def responde(endereco):
    try:
        return bool(pedir(endereco))
    except OSError:
        return False


class Servidor:
    """O Compose de produção, com nome, volumes, senha e portas só do roteiro."""

    def __init__(self):
        self.porta = porta_livre()
        self._ambiente = os.environ | {
            "CHAVE_SECRETA": secrets.token_urlsafe(50),
            "BANCO_SENHA": secrets.token_urlsafe(16),
            "BANCO_NOME": "refeitorio",
            "BANCO_USUARIO": "refeitorio",
            "DEPURAR": "0",
            "HOSTS_PERMITIDOS": "127.0.0.1",
            "ORIGENS_CONFIAVEIS": "",
            "ENDERECO_SITE": ":80",
            "PORTA_HTTP": f"127.0.0.1:{self.porta}",
            "PORTA_HTTPS": "127.0.0.1:0",
        }

    def compose(self, *argumentos, prazo=60):
        fim = subprocess.run(
            # /dev/null: o `.env` de quem roda não entra aqui.
            ["docker", "compose", "-p", PROJETO, "--env-file", "/dev/null",
             "-f", RAIZ / "servidor/compose.yaml", *argumentos],
            env=self._ambiente, stdin=subprocess.DEVNULL, capture_output=True, text=True,
            timeout=prazo,
        )
        assert fim.returncode == 0, f"compose {argumentos[0]}: {fim.stderr[-3000:]}"
        return fim.stdout

    def subir(self, *opcoes):
        self.compose("up", "-d", *opcoes, "--wait", "--wait-timeout", "120", prazo=600)
        esperar(lambda: responde(f"http://127.0.0.1:{self.porta}/saude/"), "servidor no ar")

    def apagar(self):
        self.compose("down", "-v", "--rmi", "local", "--remove-orphans", "-t", "2")

    def preparar(self):
        codigo = (RAIZ / "testes-integrados/preparar_servidor.py").read_text()
        saida = self.compose("exec", "-T", "web", "python", "manage.py", "shell", "-c", codigo)
        return json.loads(saida.splitlines()[-1])

    def matar_web(self):
        self.compose("kill", "-s", "KILL", "web")

    def soltar_banco(self):
        self.compose("unpause", "banco")
        # Parado, ele pode ter falhado na verificação de saúde, e o `web` depende dela.
        esperar(
            lambda: self.compose("ps", "banco", "--format", "{{.Health}}").strip() == "healthy",
            "banco saudável",
        )

    def registros(self, matriculas):
        """(matrícula, refeitório) de cada linha gravada, com as repetidas, em ordem."""
        consulta = " UNION ALL ".join(
            f"SELECT r.aluno_id, f.nome FROM refeicoes_{tabela} r "
            "JOIN cadastros_refeitorio f ON f.id = r.refeitorio_id WHERE r.vai_comer"
            for tabela in ("registro", "registroincerto")
        )
        saida = self.compose(
            "exec", "-T", "banco", "psql", "-U", "refeitorio", "-At", "-c", consulta
        )
        linhas = [tuple(linha.split("|")) for linha in saida.splitlines()]
        return sorted(linha for linha in linhas if linha[0] in set(matriculas))


class Rede:
    """Repassador TCP entre um terminal e o servidor.

    `ao_enviar` roda uma vez, com registros a caminho, antes de o servidor os receber.
    `ao_responder` roda uma vez, com a resposta deles pronta, que se perde.
    """

    def __init__(self, porta_do_servidor):
        self._destino = ("127.0.0.1", porta_do_servidor)
        self._escuta = socket.create_server(("127.0.0.1", 0))
        self.porta = self._escuta.getsockname()[1]
        self._abertas = set()
        self.normalizar()
        threading.Thread(target=self._aceitar, daemon=True).start()

    def normalizar(self):
        self.cortada = False
        self.recusadas = 0
        self.atraso = 0  # segundos, em cada pedaço, na ida e na volta
        self.ao_enviar = self.ao_responder = None

    def cortar(self):
        self.recusadas = 0
        self.cortada = True
        for soquete in list(self._abertas):
            self._fechar(soquete)

    def _aceitar(self):
        while True:
            terminal, _ = self._escuta.accept()
            if self.cortada:
                terminal.close()
                self.recusadas += 1
                continue
            try:
                servidor = socket.create_connection(self._destino, timeout=5)
            except OSError:
                terminal.close()
                continue
            servidor.settimeout(None)
            self._abertas |= {terminal, servidor}
            com_registros = threading.Event()
            for levar in (self._levar_pedido, self._levar_resposta):
                threading.Thread(
                    target=self._ate_fechar, args=(levar, terminal, servidor, com_registros),
                    daemon=True,
                ).start()

    def _ate_fechar(self, levar, terminal, servidor, com_registros):
        try:
            levar(terminal, servidor, com_registros)
        except OSError:
            pass  # um dos lados caiu, que é o que o roteiro provoca
        finally:
            self._fechar(terminal)
            self._fechar(servidor)

    def _levar_pedido(self, terminal, servidor, com_registros):
        pedido = b""
        while parte := terminal.recv(65536):
            pedido += parte
            if not com_registros.is_set() and b'"registros": [{' in pedido:
                com_registros.set()
                acao, self.ao_enviar = self.ao_enviar, None
                if acao:
                    acao()
            self._atrasar(terminal)
            servidor.sendall(parte)

    def _atrasar(self, terminal):
        """Na rede lenta, o que ia a caminho se perde se o terminal cair antes."""
        if self.atraso:
            time.sleep(self.atraso)
            try:
                if not terminal.recv(1, socket.MSG_PEEK | socket.MSG_DONTWAIT):
                    raise ConnectionResetError
            except BlockingIOError:
                pass  # vivo, só esperando

    def _levar_resposta(self, terminal, servidor, com_registros):
        while parte := servidor.recv(65536):
            if com_registros.is_set() and self.ao_responder:
                acao, self.ao_responder = self.ao_responder, None
                acao()
                return
            self._atrasar(terminal)
            terminal.sendall(parte)

    def _fechar(self, soquete):
        self._abertas.discard(soquete)
        try:
            soquete.shutdown(socket.SHUT_RDWR)  # solta quem está lendo
        except OSError:
            pass
        soquete.close()


class Terminal:
    """A tela (Flask) e a rotina de sincronização, em processos de verdade."""

    def __init__(self, refeitorio, token, servidor, pasta):
        self.refeitorio = refeitorio
        self.rede = Rede(servidor.porta)
        self.porta = porta_livre()
        self.endereco = f"http://127.0.0.1:{self.porta}"
        self._pasta = pasta
        self._processos = {}
        self._ambiente = os.environ | {
            "TERMINAL_BANCO": str(pasta / "terminal.sqlite3"),
            "TERMINAL_FOTOS": str(pasta / "fotos"),
            "TERMINAL_PORTA": str(self.porta),
            "TERMINAL_AJUSTAR_RELOGIO": "/bin/true",
            "TERMINAL_SERVIDOR_URL": f"http://127.0.0.1:{self.rede.porta}",
            "TERMINAL_TOKEN": token,
        }

    def ligar(self):
        """Liga o que estiver parado. A tela vem antes, porque é ela que cria o banco."""
        self._abrir("tela", "-m", "refeitorio_terminal")
        esperar(lambda: responde(f"{self.endereco}/saude/"), "tela no ar")
        self._abrir("rotina", "-c", ROTINA)

    def _abrir(self, nome, *argumentos):
        if nome in self._processos:
            return
        with open(self._pasta / f"{nome}.log", "a") as saida:
            self._processos[nome] = subprocess.Popen(
                [sys.executable, *argumentos], cwd=RAIZ / "terminal", env=self._ambiente,
                stdin=subprocess.DEVNULL, stdout=saida, stderr=saida,
            )

    def matar(self, *nomes):
        """SIGKILL, como na queda de energia: o processo não se despede."""
        processos = [self._processos.pop(nome) for nome in nomes if nome in self._processos]
        for processo in processos:
            processo.kill()
        # -SIGKILL: estava vivo até agora, não tinha caído sozinho.
        return all(processo.wait(PRAZO) == -signal.SIGKILL for processo in processos)

    def ler(self, rota):
        return json.loads(pedir(self.endereco + rota))

    def alunos(self):
        """{matrícula: nome} de todas as turmas que a tela lista."""
        return {
            aluno["matricula"]: aluno["nome"]
            for curso in self.ler("/api/turmas")
            for turma in curso["turmas"]
            for aluno in self.ler(f"/api/turmas/{turma['id']}/alunos")
        }

    def registrar(self, matricula):
        """Se volta sem erro, o aluno viu "Registrado"."""
        resposta = pedir(
            f"{self.endereco}/api/registros", {"matricula": matricula, "vai_comer": True}
        )
        assert json.loads(resposta) == {"matricula": matricula, "registrado": True}

    def esperados(self, matriculas):
        return sorted((matricula, self.refeitorio) for matricula in matriculas)

    def a_enviar(self):
        banco = f"file:{self._ambiente['TERMINAL_BANCO']}?mode=ro"
        with closing(sqlite3.connect(banco, uri=True)) as conexao:
            return {m for (m,) in conexao.execute(
                "SELECT matricula FROM registro WHERE enviado = 0"
            )}
