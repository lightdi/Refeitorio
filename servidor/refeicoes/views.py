from django.contrib import messages
from django.forms.models import model_to_dict
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_POST

from cadastros.excecoes import RegraDeCadastro
from contas.perfis import ALUNOS, exige_perfil
from refeicoes import sem_data, services
from refeicoes.forms import TerminalForm
from refeicoes.models import Terminal


@exige_perfil()
def terminais(request):
    return render(
        request, "refeicoes/terminais.html", {"terminais": services.listar_terminais()}
    )


@exige_perfil()
def terminal(request, pk=None):
    """Sem `pk`, a tela é de inclusão."""
    objeto = None if pk is None else get_object_or_404(Terminal, pk=pk)
    form = TerminalForm(
        request.POST if request.method == "POST" else None,
        initial=model_to_dict(objeto, TerminalForm.base_fields) if objeto else None,
    )
    if form.is_valid():
        try:
            services.salvar_terminal(objeto, **form.cleaned_data)
        except RegraDeCadastro as erro:
            form.add_error(None, str(erro))
        else:
            messages.success(request, "Terminal salvo.")
            return redirect("terminais")
    contexto = {
        "form": form,
        "terminal": objeto,
        "titulo": "Editar terminal" if objeto else "Novo terminal",
        "lista": "terminais",
    }
    return render(request, "refeicoes/terminal.html", contexto)


@exige_perfil()
@require_POST
@never_cache
def gerar_token(request, pk):
    """O token só existe nesta resposta: uma mensagem ou um desvio o guardaria."""
    objeto = get_object_or_404(Terminal, pk=pk)
    try:
        token = services.gerar_token(objeto)
    except RegraDeCadastro as erro:
        messages.error(request, str(erro))
        return redirect("terminal", pk)
    return render(
        request, "refeicoes/token.html", {"terminal": objeto, "token": token}
    )


@exige_perfil()
@require_POST
def revogar_token(request, pk):
    services.revogar_token(get_object_or_404(Terminal, pk=pk))
    messages.success(request, "Token revogado. O terminal não sincroniza até receber outro.")
    return redirect("terminal", pk)


@exige_perfil(ALUNOS)
def almocos_sem_data(request):
    """A lista, por GET, e os dois passos, por POST."""
    if request.method != "POST":
        primeiro, hoje = sem_data.periodo()
        contexto = {"grupos": sem_data.listar_grupos(), "primeiro": primeiro, "hoje": hoje}
        return render(request, "refeicoes/almocos_sem_data.html", contexto)

    acao, prova = request.POST.get("acao"), request.POST.get("prova", "")
    try:
        if acao in ("informar", "descartar"):
            informar = acao == "informar"
            dia = sem_data.ler_dia(request.POST.get("dia", "")) if informar else None
            grupo = sem_data.preparar(prova, dia)
            return render(
                request, "refeicoes/confirmar_sem_data.html", {"grupo": grupo}
            )
        if acao == "confirmar":
            mensagem, aviso = sem_data.confirmar(prova, request.user)
            messages.success(request, mensagem)
            if aviso:
                messages.warning(request, aviso)
    except RegraDeCadastro as erro:
        messages.error(request, str(erro))
    return redirect("almocos_sem_data")
