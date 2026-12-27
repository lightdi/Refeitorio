"""Conversa com o servidor, sem nunca passar do prazo nem mostrar o token."""

import json
import ssl
from http.client import HTTPConnection, HTTPException, HTTPSConnection
from socket import SHUT_RDWR, socket
from threading import Event, Thread
from urllib.parse import urlsplit

LIMITE_DA_RESPOSTA = 10 * 1024 * 1024
PROPRIO_APARELHO = ("localhost", "127.0.0.1", "::1")


class Falha(Exception):
    """A mensagem vai para o log: nunca leva nome, matrícula, token nem resposta."""


class ConfiguracaoInvalida(Falha):
    pass


class Servidor:
    def __init__(self, url, token):
        if not url or not token:
            raise ConfiguracaoInvalida(
                "faltam TERMINAL_SERVIDOR_URL e TERMINAL_TOKEN na configuração"
            )
        try:
            partes = urlsplit(url)
            self._endereco = (partes.hostname, partes.port)
        except ValueError:
            raise ConfiguracaoInvalida("TERMINAL_SERVIDOR_URL não é um endereço") from None
        local = partes.scheme == "http" and partes.hostname in PROPRIO_APARELHO
        if not partes.hostname or not (partes.scheme == "https" or local):
            raise ConfiguracaoInvalida("TERMINAL_SERVIDOR_URL precisa começar com https://")
        self._seguro = partes.scheme == "https"
        # Um só para todos os pedidos: ler os certificados do sistema é lento.
        self._contexto = ssl.create_default_context() if self._seguro else None
        self._caminho = partes.path.rstrip("/")
        self._cabecalhos = {"Authorization": f"Bearer {token}"}

    def enviar_json(self, rota, corpo, prazo):
        """`POST` com JSON. Devolve a resposta já lida, de qualquer formato."""
        conteudo = self._pedir("POST", rota, prazo, json.dumps(corpo).encode())
        try:
            return json.loads(conteudo)
        except (ValueError, RecursionError):
            raise Falha("a resposta do servidor não é JSON") from None

    def baixar(self, rota, prazo):
        return self._pedir("GET", rota, prazo)

    def _pedir(self, metodo, rota, prazo, corpo=None):
        """O prazo vale para o pedido inteiro, da procura do nome ao último byte.

        O do Python vale para cada leitura, e um servidor lento o renovaria a cada
        byte. Por isso o pedido roda à parte e é abandonado no fim do prazo.
        """
        conexao = self._criar_conexao(prazo)
        desistiu = Event()
        fim = {}

        def conversar():
            try:
                conexao.connect()
                # A conexão esquece o soquete se o servidor avisar que vai fechá-la.
                fim["soquete"] = conexao.sock
                # A procura do nome pode acabar depois do prazo: não envia mais nada.
                if not desistiu.is_set():
                    fim["conteudo"] = self._conversar(conexao, metodo, rota, corpo)
            except Exception as erro:
                fim["erro"] = erro
            finally:
                conexao.close()

        # daemon: um pedido preso não impede o processo de sair.
        linha = Thread(target=conversar, daemon=True)
        linha.start()
        linha.join(prazo)
        if linha.is_alive():
            desistiu.set()
            _cortar(fim.get("soquete"))
            raise Falha("o servidor não respondeu no prazo")
        if "erro" in fim:
            raise _explicar(fim["erro"]) from None
        return fim["conteudo"]

    def _criar_conexao(self, prazo):
        # O http.client não usa proxy nem segue redirecionamento.
        if self._seguro:
            return HTTPSConnection(*self._endereco, timeout=prazo, context=self._contexto)
        return HTTPConnection(*self._endereco, timeout=prazo)

    def _conversar(self, conexao, metodo, rota, corpo):
        cabecalhos = dict(self._cabecalhos)
        if corpo is not None:
            cabecalhos["Content-Type"] = "application/json"
        conexao.request(metodo, self._caminho + rota, corpo, cabecalhos)
        resposta = conexao.getresponse()
        if resposta.status == 401:
            raise Falha("o servidor recusou o token (401)")
        if resposta.status != 200:
            raise Falha(f"o servidor respondeu {resposta.status}")
        conteudo = resposta.read(LIMITE_DA_RESPOSTA + 1)
        if len(conteudo) > LIMITE_DA_RESPOSTA:
            raise Falha("a resposta do servidor passou de 10 MB")
        # `length` é o que faltou chegar. Lendo com limite, o Python não reclama.
        if resposta.length:
            raise Falha("a resposta do servidor chegou cortada")
        return conteudo


def _cortar(soquete):
    """Solta a leitura presa. Quem fecha a conexão é a linha que a usa."""
    if soquete is not None:
        try:
            # Direto no soquete: o `shutdown` do TLS desligaria a cifra no meio do uso.
            socket.shutdown(soquete, SHUT_RDWR)
        except OSError:
            pass  # já fechou


def _explicar(erro):
    if isinstance(erro, Falha):
        return erro
    if isinstance(erro, OSError):
        return Falha(f"sem contato com o servidor: {erro}")
    if isinstance(erro, HTTPException):
        # Só o tipo: a mensagem pode citar a resposta.
        return Falha(f"resposta quebrada do servidor: {type(erro).__name__}")
    # Só o tipo: a mensagem pode citar o token, se ele não couber num cabeçalho.
    return Falha(f"o pedido não pôde ser feito: {type(erro).__name__}")
