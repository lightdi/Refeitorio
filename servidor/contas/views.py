from django.contrib import messages
from django.contrib.auth import logout
from django.contrib.auth.decorators import login_required
from django.contrib.auth.views import LoginView, PasswordChangeView
from django.shortcuts import redirect, render
from django.urls import reverse_lazy
from django.views.decorators.http import require_POST

from contas.forms import EntrarForm, TrocarSenhaForm


class EntrarView(LoginView):
    """O Django confere o `next` e renova a sessão."""

    form_class = EntrarForm
    template_name = "contas/entrar.html"
    next_page = "painel"

    def dispatch(self, request, *args, **kwargs):
        # A opção pronta do Django seguiria o `next`, e daria erro se ele fosse /entrar/.
        if request.user.is_authenticated:
            return redirect("painel")
        return super().dispatch(request, *args, **kwargs)


class SenhaView(PasswordChangeView):
    """O Django mantém esta sessão aberta e encerra as outras da pessoa."""

    form_class = TrocarSenhaForm
    template_name = "contas/senha.html"
    success_url = reverse_lazy("painel")

    def form_valid(self, form):
        resposta = super().form_valid(form)
        messages.success(self.request, "Senha trocada.")
        return resposta


@require_POST
def sair(request):
    logout(request)
    return redirect("entrar")


@login_required
def painel(request):
    return render(request, "contas/painel.html")
