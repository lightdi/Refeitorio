from django.shortcuts import redirect
from django.urls import reverse

LIVRES = ("senha", "sair", "saude")


def exige_troca_da_senha_provisoria(get_response):
    """Com a senha provisória, qualquer página leva à troca."""

    def middleware(request):
        # O caminho vem antes: ler o usuário consulta o banco, e /saude/ não pode depender dele.
        livre = request.path in {reverse(nome) for nome in LIVRES}
        if not livre and getattr(request.user, "deve_trocar_senha", False):
            return redirect("senha")
        return get_response(request)

    return middleware
