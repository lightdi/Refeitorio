"""Perfis de acesso. Cada perfil é um grupo do Django, criado por migração."""

from functools import wraps

from django.contrib.auth.views import redirect_to_login
from django.core.exceptions import PermissionDenied

CARDAPIO = "Cardápio"
ALUNOS = "Alunos"


def tem_perfil(usuario, *perfis):
    """Basta ter um dos perfis. Superusuário ativo sempre tem; inativo, nunca."""
    if not usuario.is_active:
        return False
    return usuario.is_superuser or usuario.groups.filter(name__in=perfis).exists()


def exige_perfil(*perfis):
    """Protege a view. Sem argumentos, só o superusuário passa."""

    def decorador(view):
        @wraps(view)
        def protegida(request, *args, **kwargs):
            if not request.user.is_authenticated:
                return redirect_to_login(request.get_full_path())
            if not tem_perfil(request.user, *perfis):
                raise PermissionDenied
            return view(request, *args, **kwargs)

        return protegida

    return decorador
