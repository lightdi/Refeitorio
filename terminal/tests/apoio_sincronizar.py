"""Apoio dos testes do spec 025: um servidor falso de verdade e as fixtures.

O servidor escuta só em 127.0.0.1, imita o contrato dos specs 022 e 023 e falha de
propósito quando o teste pede. Nada aqui sai do aparelho. Todos os dados são
inventados, e as matrículas começam com FICT.
"""

import copy
import hashlib
import importlib
import json
import logging
import re
import socket
import sqlite3
import threading
import time
import uuid
from collections import Counter
from contextlib import closing
from datetime import datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from zoneinfo import ZoneInfo

import pytest

from test_data_ao_ligar import sudo  # noqa: F401 (proteção automática do spec 018)
from test_registro_do_aluno import ALMEIDA, BARBOSA, CAVALCANTE, consultar, inserir

FORTALEZA = ZoneInfo("America/Fortaleza")
TOKEN = "segredo-inventado-7c1f"
DANTAS = "FICT0104"
ROTA = "/api/v1/sincronizar"
ROTA_DAS_FOTOS = "/api/v1/fotos/"
MEGA = 1024 * 1024
# Se um ciclo passar disto, a rotina travou: o teste falha em vez de esperar.
LIMITE_DO_TESTE = 20
DADO_PESSOAL = re.compile(rf"FICT\d|Exemplo|{TOKEN}")
CAMPOS_ENVIADOS = {
    "id", "matricula", "turma_id", "data", "refeicao", "tipo", "vai_comer",
    "registrado_em", "data_incerta",
}


def agora():
    return datetime.now(FORTALEZA)


def dias_atras(dias):
    return agora() - timedelta(days=dias)


# --- Servidor falso ------------------------------------------------------


class ServidorFalso:
    """`falhas` e `falhas_das_fotos` valem uma vez cada, na ordem, por pedido."""

    def __init__(self, contexto_tls=None):
        self.contexto_tls = contexto_tls
        self.agora = agora()
        self.versao = None
        self.dados = None
        self.fotos = {}
        self.recusar = {}  # id: motivo
        self.ignorar = set()
        self.antes = lambda corpo: None
        self.antes_da_foto = lambda nome: None
        self.falhas = []
        self.falhas_das_fotos = []
        self.sempre = None
        self.pedidos = []
        self.erros = []
        self._mortes = 0
        self.registros = {}
        self.chegadas = Counter()
        self.soltar = threading.Event()
        self._trava = threading.Lock()
        self._porta = 0
        self.voltar()

    # Liga e desliga, sempre na mesma porta.

    def voltar(self):
        dono = self

        class Tratador(BaseHTTPRequestHandler):
            def do_GET(self):
                dono._atender(self)

            do_POST = do_GET

            def log_message(self, *_):
                pass

        self._http = ThreadingHTTPServer(("127.0.0.1", self._porta), Tratador)
        self._http.daemon_threads = True
        self._http.block_on_close = False
        self._http.handle_error = lambda *_: None
        if self.contexto_tls:
            self._http.socket = self.contexto_tls.wrap_socket(
                self._http.socket, server_side=True
            )
        self._porta = self._http.server_port
        threading.Thread(
            target=self._http.serve_forever, args=(0.01,), daemon=True
        ).start()

    def parar(self):
        self._http.shutdown()
        self._http.server_close()

    def fechar(self):
        self.soltar.set()
        self.parar()

    @property
    def url(self):
        esquema = "https" if self.contexto_tls else "http"
        return f"{esquema}://127.0.0.1:{self._porta}"

    # O que chegou.

    @property
    def envios(self):
        """O corpo de cada `POST /api/v1/sincronizar`."""
        return [p["corpo"] for p in self.pedidos if p["rota"] == ROTA]

    @property
    def lotes(self):
        return [corpo["registros"] for corpo in self.envios if corpo["registros"]]

    @property
    def fotos_pedidas(self):
        return [
            p["rota"].removeprefix(ROTA_DAS_FOTOS)
            for p in self.pedidos
            if "foto" in p["rota"]
        ]

    # O contrato.

    def publicar(self, dados):
        self.dados = dados
        texto = json.dumps(dados, sort_keys=True)
        self.versao = hashlib.sha256(texto.encode()).hexdigest()

    def publicar_foto(self, conteudo):
        nome = f"{hashlib.sha256(conteudo).hexdigest()}.jpg"
        self.fotos[nome] = conteudo
        return nome

    def processar(self, corpo):
        """Grava como o spec 022 e devolve a resposta."""
        aceitos, recusados = [], []
        with self._trava:
            for registro in corpo["registros"]:
                id_registro = registro["id"]
                self.chegadas[id_registro, registro["registrado_em"]] += 1
                if id_registro in self.ignorar:
                    continue
                if id_registro in self.recusar:
                    motivo = self.recusar[id_registro]
                    recusados.append({"id": id_registro, "motivo": motivo})
                    continue
                aceitos.append(id_registro)
                guardado = self.registros.get(id_registro)
                if guardado is None or (
                    guardado["registrado_em"] < registro["registrado_em"]
                ):
                    self.registros[id_registro] = registro
        mudou = self.versao is not None and corpo["versao_dados"] != self.versao
        return {
            "agora": self.agora.isoformat(),
            "aceitos": aceitos,
            "recusados": recusados,
            "versao_dados": self.versao,
            "dados": self.dados if mudou else None,
        }

    def anunciar_morte(self):
        """O teste vai matar uma rotina: ela pode deixar um pedido pela metade."""
        with self._trava:
            self._mortes += 1

    def _anotar_incompleto(self):
        # Cada rotina faz um pedido por vez: cada morte explica só um incompleto.
        with self._trava:
            if self._mortes:
                self._mortes -= 1
            else:
                self.erros.append("pedido incompleto, e nenhuma rotina foi morta")

    def _atender(self, pedido):
        try:
            tamanho = int(pedido.headers.get("Content-Length") or 0)
            try:
                bruto = pedido.rfile.read(tamanho)
            except ConnectionError:
                bruto = b""
            if len(bruto) < tamanho:
                # Não chegou inteiro: um servidor de verdade também não o processa.
                pedido.close_connection = True
                return self._anotar_incompleto()
            corpo = json.loads(bruto) if bruto else None
            anotado = {
                "metodo": pedido.command, "rota": pedido.path, "corpo": corpo,
                "autorizacao": pedido.headers.get("Authorization"),
            }
            self.pedidos.append(anotado)
            self._responder(pedido, corpo)
        except OSError:
            pass  # a rotina desistiu e fechou a conexão
        except Exception as erro:  # aparece no fim do teste
            self.erros.append(repr(erro))
            pedido.close_connection = True

    def _responder(self, pedido, corpo):
        if pedido.headers.get("Authorization") != f"Bearer {TOKEN}":
            return responder(401, {"erro": "token recusado"})(self, pedido, corpo)
        if pedido.path == "/api/v1/hora" and pedido.command == "GET":
            return enviar(pedido, 200, {"agora": self.agora.isoformat()})
        if pedido.path == ROTA and pedido.command == "POST":
            self.antes(corpo)
            falha = self.falhas.pop(0) if self.falhas else self.sempre
            if falha:
                return falha(self, pedido, corpo)
            return enviar(pedido, 200, self.processar(corpo))
        if pedido.path.startswith(ROTA_DAS_FOTOS) and pedido.command == "GET":
            nome = pedido.path.removeprefix(ROTA_DAS_FOTOS)
            self.antes_da_foto(nome)
            if self.falhas_das_fotos:
                return self.falhas_das_fotos.pop(0)(self, pedido, nome)
            if nome in self.fotos:
                return enviar(pedido, 200, self.fotos[nome], tipo="image/jpeg")
        return enviar(pedido, 404, {"erro": "não existe"})


def enviar(pedido, situacao, corpo, tipo="application/json", tamanho=None, **cabecalhos):
    if not isinstance(corpo, bytes):
        corpo = json.dumps(corpo).encode()
    pedido.send_response(situacao)
    pedido.send_header("Content-Type", tipo)
    if tamanho is not False:
        tamanho = len(corpo) if tamanho is None else tamanho
        pedido.send_header("Content-Length", str(tamanho))
    for nome, valor in cabecalhos.items():
        pedido.send_header(nome, valor)
    pedido.end_headers()
    pedido.wfile.write(corpo)
    pedido.wfile.flush()


# --- Falhas de propósito: cada uma recebe (servidor, pedido, corpo) ---------


def responder(situacao, conteudo, **cabecalhos):
    return lambda servidor, pedido, corpo: enviar(
        pedido, situacao, conteudo, **cabecalhos
    )


def responder_erro(situacao, **cabecalhos):
    """O corpo é uma resposta perfeita, que não pode valer, e cita dados pessoais."""

    def falhar(servidor, pedido, corpo):
        enviar(pedido, situacao, {
            "agora": servidor.agora.isoformat(),
            "aceitos": [registro["id"] for registro in corpo["registros"]],
            "recusados": [],
            "versao_dados": "versao-de-uma-resposta-com-erro",
            "dados": pacote(alunos=[aluno(DANTAS)]),
            "erro": f"{ALMEIDA} Aluno Exemplo Almeida {TOKEN}",
        }, **cabecalhos)

    return falhar


def gravar_e_sumir(servidor, pedido, corpo):
    """O servidor gravou, e a resposta se perdeu."""
    servidor.processar(corpo)
    pedido.close_connection = True
    pedido.connection.shutdown(socket.SHUT_RDWR)


def gravar_e_prender(servidor, pedido, corpo):
    servidor.processar(corpo)
    prender(servidor, pedido, corpo)


def prender(servidor, pedido, corpo):
    """Não responde nada até o fim do teste."""
    servidor.soltar.wait(LIMITE_DO_TESTE * 2)
    pedido.close_connection = True


def gotejar(servidor, pedido, corpo):
    """Um byte de cada vez: nunca fica parado, mas também nunca termina."""
    enviar(pedido, 200, b"{", tamanho=100_000)
    while not servidor.soltar.wait(0.03):
        pedido.wfile.write(b" ")
        pedido.wfile.flush()


def gotejar_o_cabecalho(servidor, pedido, corpo):
    """Como `gotejar`, mas antes de a resposta começar."""
    pedido.wfile.write(b"HTTP/1.0 200 OK\r\nX-Demora: ")
    while not servidor.soltar.wait(0.03):
        pedido.wfile.write(b"a")
        pedido.wfile.flush()


def cortar_no_meio(servidor, pedido, corpo):
    """Metade da resposta, com o tamanho da inteira."""
    if isinstance(corpo, str):
        inteiro = servidor.fotos[corpo]
    else:
        inteiro = json.dumps(servidor.processar(corpo)).encode()
    enviar(pedido, 200, inteiro[: len(inteiro) // 2], tamanho=len(inteiro))


def demorar(segundos):
    def falhar(servidor, pedido, corpo):
        time.sleep(segundos)
        if isinstance(corpo, str):
            enviar(pedido, 200, servidor.fotos[corpo])
        else:
            enviar(pedido, 200, servidor.processar(corpo))

    return falhar


def encher(tamanho):
    """Resposta válida, completada com espaços até `tamanho` bytes."""

    def falhar(servidor, pedido, corpo):
        inteiro = json.dumps(servidor.processar(corpo)).encode()
        enviar(pedido, 200, inteiro.ljust(tamanho))

    return falhar


# --- Pacote --------------------------------------------------------------


def aluno(matricula, nome="Aluno Exemplo Novo", turma_id=1):
    return {"matricula": matricula, "nome": nome, "turma_id": turma_id}


def cardapio(dias=0, foto=None, itens=("Arroz", "Feijão")):
    return {
        "data": (agora() + timedelta(days=dias)).date().isoformat(),
        "refeicao": "almoco", "foto": foto, "itens": list(itens),
    }


def pacote(**mudancas):
    """Um pacote bom, diferente do que o banco dos testes já tem."""
    return {
        "cursos": [{"id": 1, "nome": "Curso Novo"}, {"id": 2, "nome": "Outro Curso"}],
        "turmas": [
            {"id": 1, "curso_id": 1, "nome": "Primeira", "ordem": 1},
            {"id": 3, "curso_id": 2, "nome": "Terceira", "ordem": 2},
        ],
        "alunos": [
            aluno(ALMEIDA, "Aluno Exemplo Almeida"),
            aluno(BARBOSA, "Aluna Exemplo Barbosa", 3),
            aluno(DANTAS, "Aluno Exemplo Dantas", 3),
        ],
        "cardapios": [cardapio(), cardapio(1)],
    } | copy.deepcopy(mudancas)


# --- Banco ---------------------------------------------------------------


COLUNAS = (
    "id", "matricula", "turma_id", "data", "refeicao", "tipo", "vai_comer",
    "registrado_em", "enviado",
)


def semear(caminho, quantidade=1, tabela="registro", inicio=None, passo=1, **outros):
    """Grava de uma vez, do mais novo ao mais antigo. Devolve os ids, na ordem da hora."""
    from refeitorio_terminal import banco

    inicio = inicio or agora() - timedelta(hours=1)
    linhas = []
    for numero in range(quantidade):
        instante = inicio + timedelta(seconds=numero * passo)
        linhas.append({
            "id": str(uuid.uuid4()), "matricula": f"FICT5{uuid.uuid4().hex[:12]}",
            "turma_id": 1, "data": instante.date().isoformat(), "refeicao": "almoco",
            "tipo": "presenca", "vai_comer": 1, "registrado_em": instante.isoformat(),
            "enviado": 0,
        } | outros)
    marcas = ", ".join(f":{coluna}" for coluna in COLUNAS)
    with closing(banco.conectar(str(caminho))) as conexao, conexao:
        conexao.executemany(
            f"INSERT INTO {tabela} ({', '.join(COLUNAS)}) VALUES ({marcas})",
            reversed(linhas),
        )
    return [linha["id"] for linha in linhas]


def pendentes(caminho, tabela="registro"):
    linhas = consultar(caminho, f"SELECT id FROM {tabela} WHERE enviado = 0")
    return {id_registro for (id_registro,) in linhas}


def guardados(caminho, tabela="registro"):
    return {id_registro for (id_registro,) in consultar(caminho, f"SELECT id FROM {tabela}")}


def ler_configuracao(caminho, chave):
    linhas = consultar(
        caminho, "SELECT valor FROM configuracao WHERE chave = ?", (chave,)
    )
    return linhas[0][0] if linhas else None


def ler_dados(caminho):
    """Tudo o que o pacote troca, e a versão dele."""
    return {
        tabela: sorted(consultar(caminho, f"SELECT * FROM {tabela}"))
        for tabela in ("curso", "turma", "aluno", "cardapio")
    } | {"versao": ler_configuracao(caminho, "versao_dados")}


def matriculas(caminho):
    return {m for (m,) in consultar(caminho, "SELECT matricula FROM aluno")}


def conferir_banco_livre(caminho):
    """Falha se a rotina tiver uma transação aberta, de escrita ou de leitura."""
    with closing(sqlite3.connect(caminho, timeout=0, isolation_level=None)) as conexao:
        conexao.execute(
            "INSERT INTO configuracao VALUES ('prova', '1') "
            "ON CONFLICT (chave) DO UPDATE SET valor = valor || '1'"
        )
        # Um leitor parado num momento antigo do banco impede o checkpoint.
        ocupado, *_ = conexao.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()
    assert ocupado == 0, "há uma leitura aberta durante a rede"


# --- Fixtures ------------------------------------------------------------


@pytest.fixture(autouse=True)
def rede(monkeypatch):
    """Impede e anota qualquer conexão para fora do próprio aparelho."""
    for nome in ("http_proxy", "https_proxy", "all_proxy", "no_proxy"):
        monkeypatch.delenv(nome, raising=False)
        monkeypatch.delenv(nome.upper(), raising=False)
    tentativas = []
    procurar, conectar = socket.getaddrinfo, socket.socket.connect
    locais = ("127.0.0.1", "::1", "localhost")

    def conferir(endereco):
        if endereco not in locais:
            tentativas.append(endereco)
            raise socket.gaierror("bloqueado no teste")

    def procurar_local(endereco, *argumentos, **outros):
        conferir(endereco)
        return procurar(endereco, *argumentos, **outros)

    def conectar_local(soquete, endereco):
        if soquete.family in (socket.AF_INET, socket.AF_INET6):
            conferir(endereco[0])
        return conectar(soquete, endereco)

    monkeypatch.setattr(socket, "getaddrinfo", procurar_local)
    monkeypatch.setattr(socket.socket, "connect", conectar_local)
    return tentativas


@pytest.fixture(autouse=True)
def registro_do_log(caplog, capfd, tmp_path):
    """Em todo teste: nenhum nome, matrícula ou token no log nem na saída."""
    caplog.set_level(logging.DEBUG)
    yield
    formato = logging.Formatter("%(levelname)s %(message)s")
    textos = [formato.format(registro) for registro in caplog.get_records("call")]
    textos += capfd.readouterr()
    textos += [saida.read_text() for saida in tmp_path.glob("saida-*.log")]
    for texto in textos:
        assert not DADO_PESSOAL.search(texto), f"dado pessoal ou token no log: {texto}"


@pytest.fixture
def avisos(caplog):
    """O texto de tudo o que foi ao log como aviso ou erro."""
    return lambda: "\n".join(
        registro.getMessage()
        for registro in caplog.records
        if registro.levelno >= logging.WARNING
    )


@pytest.fixture
def criar_servidor():
    abertos = []

    def criar(**opcoes):
        abertos.append(ServidorFalso(**opcoes))
        return abertos[-1]

    yield criar
    for servidor in abertos:
        servidor.fechar()
    assert [erro for servidor in abertos for erro in servidor.erros] == []


@pytest.fixture
def servidor(criar_servidor):
    return criar_servidor()


@pytest.fixture
def caminho(tmp_path):
    """Banco com um curso, duas turmas, três alunos, um cardápio e a escolha da tela."""
    from refeitorio_terminal import banco, relogio

    caminho = tmp_path / "terminal.sqlite3"
    banco.preparar(str(caminho))
    relogio.confirmar(str(caminho), datetime(2026, 12, 16, 12, tzinfo=FORTALEZA))
    inserir(caminho, "curso", id=1, nome="Curso Antigo")
    inserir(caminho, "turma", id=1, curso_id=1, nome="1º ano", ordem=1)
    inserir(caminho, "turma", id=2, curso_id=1, nome="2º ano", ordem=2)
    inserir(caminho, "aluno", matricula=ALMEIDA, nome="Aluno Exemplo Almeida", turma_id=1)
    inserir(caminho, "aluno", matricula=BARBOSA, nome="Aluna Exemplo Barbosa", turma_id=1)
    inserir(
        caminho, "aluno", matricula=CAVALCANTE, nome="Aluno Exemplo Cavalcante", turma_id=2
    )
    inserir(
        caminho, "cardapio", data=agora().date().isoformat(), refeicao="almoco",
        foto=None, itens='["Sopa"]',
    )
    inserir(caminho, "configuracao", chave="versao_dados", valor="versao-antiga")
    inserir(caminho, "configuracao", chave="ultima_turma", valor="1")
    return caminho


@pytest.fixture
def fotos(tmp_path):
    """A pasta das fotos, que ainda não existe."""
    return tmp_path / "fotos"


@pytest.fixture
def configuracao(caminho, fotos, servidor):
    return {
        "TERMINAL_BANCO": str(caminho),
        "TERMINAL_FOTOS": str(fotos),
        "TERMINAL_SERVIDOR_URL": servidor.url,
        "TERMINAL_TOKEN": TOKEN,
        # O `sudo` é o substituto da fixture `sudo`, achado pelo PATH.
        "TERMINAL_AJUSTAR_RELOGIO": "sudo -n /usr/local/sbin/ajustar-relogio",
    }


@pytest.fixture
def prazos(monkeypatch):
    """Encurta os prazos do módulo. Sem raising=False: os nomes são do contrato."""

    def mudar(**valores):
        modulo = importlib.import_module("refeitorio_terminal.sincronizar")
        for nome, valor in valores.items():
            monkeypatch.setattr(modulo, nome, valor)

    return mudar


@pytest.fixture
def iniciar_ciclo(configuracao):
    """Começa um ciclo em outra linha de execução; devolve a função que o espera."""

    def iniciar(**mudancas):
        modulo = importlib.import_module("refeitorio_terminal.sincronizar")
        fim = {}

        def rodar():
            comeco = time.monotonic()
            try:
                fim["resultado"] = modulo.sincronizar(configuracao | mudancas)
            except BaseException as erro:
                fim["erro"] = erro
            fim["duracao"] = time.monotonic() - comeco

        linha = threading.Thread(target=rodar, daemon=True)
        linha.start()

        def esperar_fim():
            linha.join(LIMITE_DO_TESTE)
            assert not linha.is_alive(), "o ciclo não terminou"
            if "erro" in fim:
                raise fim["erro"]
            assert type(fim["resultado"]) is bool, "o ciclo diz se deu certo"
            iniciar.duracao = fim["duracao"]
            return fim["resultado"]

        return esperar_fim

    return iniciar


@pytest.fixture
def ciclo(iniciar_ciclo):
    """Faz um ciclo inteiro e devolve se deu certo."""
    return lambda **mudancas: iniciar_ciclo(**mudancas)()


def aguardar(condicao, o_que, limite=10):
    fim = time.monotonic() + limite
    while time.monotonic() < fim:
        if condicao():
            return
        time.sleep(0.01)
    pytest.fail(f"Passou o prazo de {limite} s sem {o_que}")
