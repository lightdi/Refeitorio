import hashlib
import secrets
from datetime import timedelta

from django.db import transaction
from django.utils import timezone

from cadastros.excecoes import RegraDeCadastro
from cadastros.services import _gravar, _travar
from refeicoes.models import Terminal

BYTES_DO_TOKEN = 32
PRAZO_SEM_CONTATO = timedelta(hours=24)


class TokenNovo(str):
    """O token em claro. Não se mostra na página de erro, que exibe as variáveis.

    O `sensitive_variables` do Django não serve: com DEPURAR=1 ele não esconde nada.
    """

    def __repr__(self):
        return "<token escondido>"


def _resumir(token):
    # `surrogatepass`: um cabeçalho malformado não pode dar erro, só não achar ninguém.
    return hashlib.sha256(token.encode("utf-8", "surrogatepass")).hexdigest()


def terminal_do_token(token):
    """O terminal ativo dono do token, ou None."""
    if not token:
        return None
    return Terminal.objects.filter(ativo=True, resumo_do_token=_resumir(token)).first()


def listar_terminais():
    """Cada terminal traz `situacao`, o texto que aparece na lista."""
    terminais = list(Terminal.objects.select_related("refeitorio"))
    limite = timezone.now() - PRAZO_SEM_CONTATO
    for terminal in terminais:
        terminal.situacao = _situacao(terminal, limite)
    return terminais


def _situacao(terminal, limite):
    if not terminal.ativo:
        return "Inativo"
    if not terminal.resumo_do_token:
        return "Sem token"
    ultima = terminal.ultima_sincronizacao
    if ultima is None or ultima < limite:
        return "Sem contato"
    return "Conectado"


@transaction.atomic
def salvar_terminal(objeto=None, *, nome, refeitorio, ativo):
    # Lido de novo, com a linha travada: o token pode ter sido revogado há pouco.
    terminal = _travar(objeto) if objeto else Terminal()
    terminal.refeitorio = refeitorio
    terminal.ativo = ativo
    return _gravar(terminal, nome, "Já existe um terminal com esse nome.")


@transaction.atomic
def gerar_token(terminal):
    """Devolve o token, que não fica guardado em lugar nenhum. O anterior deixa de valer."""
    atual = _travar(terminal)
    if not atual.ativo:
        raise RegraDeCadastro("Terminal inativo. Ative antes de gerar o token.")
    token = TokenNovo(secrets.token_urlsafe(BYTES_DO_TOKEN))
    atual.resumo_do_token = _resumir(token)
    atual.save(update_fields=["resumo_do_token"])
    return token


def revogar_token(terminal):
    Terminal.objects.filter(pk=terminal.pk).update(resumo_do_token="")
