from django.contrib import messages
from django.contrib.auth import get_user_model, logout
from django.contrib.auth.decorators import login_required
from django.contrib.auth.views import LoginView, PasswordChangeView
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse_lazy
from django.utils.formats import date_format
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_POST

from contas import services
from contas.excecoes import RegraDeUsuario
from contas.forms import (
    O_QUE_PODE_FAZER,
    EditarUsuarioForm,
    EntrarForm,
    NovoUsuarioForm,
    TrocarSenhaForm,
)
from contas.perfis import ALUNOS, CARDAPIO, exige_perfil, tem_perfil
from relatorios.services import painel_do_dia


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
    contexto = {}
    # Sem perfil, nenhum número é nem consultado.
    if tem_perfil(request.user, CARDAPIO, ALUNOS):
        dados = painel_do_dia()
        contexto = {
            "painel": dados,
            "grafico": {
                "titulo": "Refeições nas últimas duas semanas",
                "rotulos": [
                    [date_format(d.inicio, "D"), date_format(d.inicio, "d/m")]
                    for d in dados.dias
                ],
                "valores": [d.total for d in dados.dias],
            },
            "pode_cardapio": tem_perfil(request.user, CARDAPIO),
        }
    return render(request, "contas/painel.html", contexto)


@exige_perfil()
def usuarios(request):
    pessoas = get_user_model().objects.order_by("first_name", "username")
    linhas = []
    for pessoa in pessoas.prefetch_related("groups"):
        perfis = sorted(grupo.name for grupo in pessoa.groups.all())
        pode = [O_QUE_PODE_FAZER[p] for p in perfis if p in O_QUE_PODE_FAZER]
        linhas.append({"pessoa": pessoa, "perfis": perfis, "pode": pode})
    return render(request, "contas/usuarios.html", {"linhas": linhas})


@exige_perfil()
@never_cache
def novo_usuario(request):
    form = NovoUsuarioForm(request.POST if request.method == "POST" else None)
    if form.is_valid():
        try:
            usuario, senha = services.criar_usuario(**form.cleaned_data)
        except RegraDeUsuario as erro:
            form.add_error(None, str(erro))
        else:
            return _mostrar_senha(request, usuario, senha, "Usuário criado")
    return _formulario_de_usuario(request, form)


@exige_perfil()
def editar_usuario(request, pk):
    usuario = get_object_or_404(get_user_model(), pk=pk)
    if request.method != "POST":
        return _formulario_de_usuario(request, _form_preenchido(usuario), usuario)
    form = EditarUsuarioForm(request.POST)
    if form.is_valid():
        try:
            services.alterar_usuario(usuario, autor=request.user, **form.cleaned_data)
        except RegraDeUsuario as erro:
            form.add_error(None, str(erro))
        else:
            messages.success(request, "Usuário alterado.")
            return redirect("usuarios")
    return _formulario_de_usuario(request, form, usuario)


@exige_perfil()
@require_POST
@never_cache
def redefinir_senha(request, pk):
    usuario = get_object_or_404(get_user_model(), pk=pk)
    try:
        senha = services.redefinir_senha(usuario, autor=request.user)
    except RegraDeUsuario as erro:
        return _formulario_de_usuario(
            request, _form_preenchido(usuario), usuario, erro_da_senha=str(erro)
        )
    return _mostrar_senha(request, usuario, senha, "Senha redefinida")


def _form_preenchido(usuario):
    return EditarUsuarioForm(
        initial={
            "nome": usuario.first_name,
            "perfis": list(usuario.groups.values_list("name", flat=True)),
            "superusuario": usuario.is_superuser,
            "ativo": usuario.is_active,
        }
    )


def _formulario_de_usuario(request, form, usuario=None, erro_da_senha=None):
    """`usuario` é quem está sendo editado; sem ele, a tela é a de criar."""
    contexto = {
        "form": form,
        "usuario": usuario,
        "erro_da_senha": erro_da_senha,
    }
    return render(request, "contas/usuario.html", contexto)


def _mostrar_senha(request, usuario, senha, titulo):
    """Só nesta resposta: uma mensagem do Django ou um redirecionamento a guardaria."""
    contexto = {"usuario": usuario, "senha": senha, "titulo": titulo}
    return render(request, "contas/senha_provisoria.html", contexto)
