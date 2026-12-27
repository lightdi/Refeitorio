"""API dos terminais: só o HTTP e o JSON. As regras ficam em `services.py` e `pacote.py`."""

import json
import logging
import traceback
from functools import wraps

from django.core.exceptions import RequestDataTooBig
from django.http import Http404, HttpResponseBase, JsonResponse
from django.utils import timezone
from django.views.decorators.csrf import csrf_exempt

from cardapios.views import entregar_foto
from refeicoes.pacote import dados_para_o_terminal
from refeicoes.services import TokenNaoVale, receber_registros, terminal_do_token

logger = logging.getLogger(__name__)

TAMANHO_MAXIMO = 1024 * 1024  # bytes
REGISTROS_POR_ENVIO = 500


class ErroDaApi(Exception):
    def __init__(self, status, mensagem):
        super().__init__(mensagem)
        self.status = status


def _erro(status, mensagem):
    return JsonResponse({"erro": mensagem}, status=status)


def rota(metodo):
    """Exige o token e o método. A função recebe também o terminal dono do token.

    Ela devolve o conteúdo do JSON, ou a resposta pronta se não for JSON.

    Todo erro vira JSON aqui, então a página de erro do Django nunca mostra o token.
    """

    def decorar(funcao):
        @csrf_exempt
        @wraps(funcao)
        def atender(request, **do_endereco):
            try:
                terminal = terminal_do_token(_token(request))
                if terminal is None:
                    raise TokenNaoVale
                if request.method != metodo:
                    resposta = _erro(405, "metodo nao permitido")
                    resposta["Allow"] = metodo
                    return resposta
                resposta = funcao(request, terminal, **do_endereco)
                if isinstance(resposta, HttpResponseBase):
                    return resposta
                return JsonResponse(resposta)
            except TokenNaoVale:
                return _erro(401, "token ausente ou invalido")
            except Http404:
                return _erro(404, "nao encontrado")
            except ErroDaApi as erro:
                return _erro(erro.status, str(erro))
            except Exception as erro:  # noqa: BLE001
                _anotar(erro)
                return _erro(500, "erro interno")

        return atender

    return decorar


def _token(request):
    esquema, _, token = request.headers.get("Authorization", "").partition(" ")
    return token if esquema.lower() == "bearer" else ""


def _anotar(erro):
    """Anota o tipo e o lugar do erro. O texto fica fora: o do banco traz a matrícula."""
    causa = type(erro.__cause__).__name__ if erro.__cause__ else "sem causa"
    lugar = "".join(traceback.format_tb(erro.__traceback__))
    logger.error("Erro na API: %s (%s)\n%s", type(erro).__name__, causa, lugar)


@rota("GET")
def hora(request, terminal):
    return {"agora": _agora()}


@rota("POST")
def sincronizar(request, terminal):
    versao_enviada, registros = _ler_envio(request)
    aceitos, recusados = receber_registros(terminal, registros)
    versao, dados = _dados_ou_nada(versao_enviada)
    return {
        "agora": _agora(),
        "aceitos": aceitos,
        "recusados": recusados,
        "versao_dados": versao,
        "dados": dados,
    }


def _dados_ou_nada(versao_enviada):
    """Os registros já estão gravados: uma falha aqui não pode virar erro na resposta."""
    try:
        return dados_para_o_terminal(versao_enviada)
    except Exception as erro:  # noqa: BLE001
        _anotar(erro)
        return versao_enviada if isinstance(versao_enviada, str) else None, None


@rota("GET")
def foto(request, terminal, resumo):
    return entregar_foto(resumo)


@csrf_exempt
def nao_encontrado(request):
    return _erro(404, "endereco inexistente")


def _agora():
    return timezone.localtime().isoformat()


def _ler_envio(request):
    """A versão dos dados, sem conferir, e a lista de registros."""
    if request.content_type != "application/json":
        raise ErroDaApi(415, "envie application/json")
    try:
        corpo = request.body
    except RequestDataTooBig:  # o limite do Django, maior que o daqui
        corpo = None
    if corpo is None or len(corpo) > TAMANHO_MAXIMO:
        raise ErroDaApi(413, "corpo maior que 1 MB")

    try:
        envio = json.loads(corpo, parse_constant=_recusar_constante)
    except (ValueError, RecursionError):
        raise ErroDaApi(400, "json invalido") from None
    registros = envio.get("registros") if isinstance(envio, dict) else None
    if not isinstance(registros, list) or not all(isinstance(r, dict) for r in registros):
        raise ErroDaApi(400, "formato invalido")
    if len(registros) > REGISTROS_POR_ENVIO:
        raise ErroDaApi(413, "mais de 500 registros")
    return envio.get("versao_dados"), registros


def _recusar_constante(nome):
    # O Python lê NaN e Infinity, que não existem em JSON.
    raise ValueError(nome)
