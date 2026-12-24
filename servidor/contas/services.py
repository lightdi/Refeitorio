import secrets
import string

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.db import connection, transaction
from django.utils import timezone

from contas.excecoes import RegraDeUsuario

# Sem os caracteres que se confundem na leitura.
CARACTERES_DA_SENHA = "".join(
    c for c in string.ascii_letters + string.digits if c not in "0O1lI"
)
TAMANHO_DA_SENHA = 12

# Número qualquer, que nenhuma outra trava deste banco pode repetir.
TRAVA_DO_CADASTRO = 9_001


def _travar_cadastro():
    """Uma alteração por vez, até o fim da transação: quem espera já lê o resultado."""
    with connection.cursor() as cursor:
        cursor.execute("SELECT pg_advisory_xact_lock(%s)", [TRAVA_DO_CADASTRO])


def _gerar_senha():
    return "".join(
        secrets.choice(CARACTERES_DA_SENHA) for _ in range(TAMANHO_DA_SENHA)
    )


def _grupos_exigidos(perfis, superusuario):
    grupos = list(Group.objects.filter(name__in=perfis))
    if not grupos and not superusuario:
        raise RegraDeUsuario("Escolha ao menos um perfil ou marque Superusuário.")
    return grupos


def login_gravado(digitado):
    """O login como está no banco: a caixa exata ou, sem ela, o único que combine.

    Sem nenhum, ou com mais de um, devolve o digitado, que não é o login de ninguém.
    """
    parecidos = list(
        get_user_model()
        .objects.filter(username__iexact=digitado)
        .values_list("username", flat=True)
    )
    if digitado not in parecidos and len(parecidos) == 1:
        return parecidos[0]
    return digitado


@transaction.atomic
def criar_usuario(nome, login, perfis, superusuario=False):
    """Devolve o usuário e a senha provisória, que não fica guardada em lugar nenhum."""
    Usuario = get_user_model()
    login = Usuario.normalize_username(login)
    _travar_cadastro()
    if Usuario.objects.filter(username__iexact=login).exists():
        raise RegraDeUsuario("Já existe um usuário com este login.")
    grupos = _grupos_exigidos(perfis, superusuario)

    senha = _gerar_senha()
    usuario = Usuario.objects.create_user(
        username=login,
        password=senha,
        first_name=nome,
        is_superuser=superusuario,
        deve_trocar_senha=True,
    )
    usuario.groups.set(grupos)
    return usuario, senha


@transaction.atomic
def alterar_usuario(usuario, *, autor, nome, perfis, superusuario, ativo):
    _travar_cadastro()
    # Lido de novo: outra pessoa pode ter alterado enquanto esta esperava.
    atual = get_user_model().objects.get(pk=usuario.pk)
    rebaixa = atual.is_superuser and not superusuario
    if atual.pk == autor.pk and (rebaixa or not ativo):
        raise RegraDeUsuario(
            "Você não pode inativar nem rebaixar a si mesmo. Peça a outro superusuário."
        )
    if atual.is_superuser and atual.is_active and (rebaixa or not ativo):
        _exigir_outro_superusuario(atual)
    grupos = _grupos_exigidos(perfis, superusuario)

    if atual.is_active and not ativo:
        # Encerra as sessões da pessoa, sem trocar a senha: ver `Usuario`.
        atual.date_joined = timezone.now()
    atual.first_name = nome
    atual.is_superuser = superusuario
    atual.is_active = ativo
    atual.save(
        update_fields=["first_name", "is_superuser", "is_active", "date_joined"]
    )
    atual.groups.set(grupos)


def _exigir_outro_superusuario(usuario):
    outros = get_user_model().objects.filter(is_superuser=True, is_active=True)
    if not outros.exclude(pk=usuario.pk).exists():
        raise RegraDeUsuario("O sistema precisa de ao menos um superusuário ativo.")


@transaction.atomic
def redefinir_senha(usuario, *, autor=None):
    """Devolve a senha provisória. Trocar a senha já encerra as sessões da pessoa."""
    if autor is not None and autor.pk == usuario.pk:
        raise RegraDeUsuario("A sua própria senha se troca em Trocar a senha.")
    _travar_cadastro()
    atual = get_user_model().objects.get(pk=usuario.pk)
    if not atual.is_active:
        raise RegraDeUsuario("Usuário inativo. Reative antes de redefinir a senha.")

    senha = _gerar_senha()
    atual.set_password(senha)
    atual.deve_trocar_senha = True
    atual.save(update_fields=["password", "deve_trocar_senha"])
    return senha
