from django.contrib import messages
from django.forms.models import model_to_dict
from django.shortcuts import get_object_or_404, redirect, render

from cadastros import services
from cadastros.excecoes import RegraDeCadastro
from cadastros.forms import CursoForm, RefeitorioForm, TurmaForm
from cadastros.models import Curso, Refeitorio, Turma
from contas.perfis import ALUNOS, exige_perfil


@exige_perfil(ALUNOS)
def cursos(request):
    return render(
        request, "cadastros/cursos.html", {"cursos": services.cursos_com_turmas()}
    )


@exige_perfil(ALUNOS)
def curso(request, pk=None):
    objeto = _obter(Curso, pk)
    return _formulario(
        request,
        CursoForm,
        services.salvar_curso,
        objeto,
        titulo="Editar curso" if objeto else "Novo curso",
        aviso="Curso salvo.",
        lista="cursos",
    )


@exige_perfil(ALUNOS)
def turma(request, pk=None):
    objeto = _obter(Turma, pk)
    return _formulario(
        request,
        TurmaForm,
        services.salvar_turma,
        objeto,
        titulo="Editar turma" if objeto else "Nova turma",
        aviso="Turma salva.",
        lista="cursos",
        inicial={"curso": request.GET.get("curso")},
    )


@exige_perfil()
def refeitorios(request):
    return render(
        request,
        "cadastros/refeitorios.html",
        {"refeitorios": Refeitorio.objects.order_by("nome")},
    )


@exige_perfil()
def refeitorio(request, pk=None):
    objeto = _obter(Refeitorio, pk)
    return _formulario(
        request,
        RefeitorioForm,
        services.salvar_refeitorio,
        objeto,
        titulo="Editar refeitório" if objeto else "Novo refeitório",
        aviso="Refeitório salvo.",
        lista="refeitorios",
    )


def _obter(modelo, pk):
    """Sem `pk`, a tela é de inclusão."""
    return None if pk is None else get_object_or_404(modelo, pk=pk)


def _formulario(
    request, form_class, salvar, objeto, *, titulo, aviso, lista, inicial=None
):
    """Inclui ou edita. A recusa do serviço volta ao formulário com o que foi digitado."""
    form = form_class(
        request.POST if request.method == "POST" else None,
        initial=model_to_dict(objeto) if objeto else inicial,
    )
    if form.is_valid():
        try:
            salvar(objeto, **form.cleaned_data)
        except RegraDeCadastro as erro:
            form.add_error(None, str(erro))
        else:
            messages.success(request, aviso)
            return redirect(lista)
    return render(
        request, "formulario.html", {"form": form, "titulo": titulo, "lista": lista}
    )
