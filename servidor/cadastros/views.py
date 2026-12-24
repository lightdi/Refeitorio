from functools import partial

from django.contrib import messages
from django.core.paginator import Paginator
from django.forms.models import model_to_dict
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils.html import format_html

from cadastros import services
from cadastros.excecoes import RegraDeCadastro
from cadastros.forms import AlunoForm, AlunoNovoForm, CursoForm, RefeitorioForm, TurmaForm
from cadastros.models import Aluno, Curso, Refeitorio, Turma
from contas.perfis import ALUNOS, exige_perfil

ALUNOS_POR_PAGINA = 50
SITUACOES = {"ativos": "Ativos", "inativos": "Inativos", "todos": "Todos"}


@exige_perfil(ALUNOS)
def alunos(request):
    """Filtro inválido é ignorado: só vale o que está entre as opções da tela."""
    cursos = list(services.cursos_com_turmas())
    turmas = [turma for curso in cursos for turma in curso.turmas]

    curso = _escolhido(cursos, request.GET.get("curso"))
    cursos_da_turma = [curso] if curso else cursos
    turma = _escolhido(
        [turma for curso in cursos_da_turma for turma in curso.turmas],
        request.GET.get("turma"),
    )
    situacao = request.GET.get("situacao")
    if situacao not in SITUACOES:
        situacao = "ativos"
    busca = request.GET.get("busca", "")

    encontrados = services.buscar_alunos(
        curso=curso, turma=turma, situacao=situacao, busca=busca
    )
    pagina = Paginator(encontrados, ALUNOS_POR_PAGINA).get_page(request.GET.get("pagina"))
    return render(
        request,
        "cadastros/alunos.html",
        {
            "pagina": pagina,
            "cursos": cursos,
            "cursos_da_turma": cursos_da_turma,
            "situacoes": SITUACOES.items(),
            "curso": curso,
            "turma": turma,
            "situacao": situacao,
            "busca": busca,
            # Sempre os gerais, mesmo com filtro.
            "alunos_ativos": sum(curso.alunos_ativos for curso in cursos),
            "turmas_ativas": sum(turma.ativa for turma in turmas),
        },
    )


def _escolhido(objetos, pk):
    return next((objeto for objeto in objetos if str(objeto.pk) == pk), None)


@exige_perfil(ALUNOS)
def aluno_novo(request):
    return _formulario(
        request,
        AlunoNovoForm,
        services.incluir_aluno,
        titulo="Novo aluno",
        aviso="Aluno salvo.",
        lista="alunos",
    )


@exige_perfil(ALUNOS)
def aluno(request, matricula):
    if "\0" in matricula:  # O PostgreSQL não aceita nem procurar.
        raise Http404
    objeto = get_object_or_404(Aluno, pk=matricula)
    return _formulario(
        request,
        AlunoForm,
        partial(services.alterar_aluno, objeto),
        titulo=f"Editar aluno {objeto.matricula}",
        aviso="Aluno salvo.",
        lista="alunos",
        inicial=_valores(objeto),
    )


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
        partial(services.salvar_curso, objeto),
        titulo="Editar curso" if objeto else "Novo curso",
        aviso="Curso salvo.",
        lista="cursos",
        inicial=_valores(objeto),
    )


@exige_perfil(ALUNOS)
def turma(request, pk=None):
    objeto = _obter(Turma, pk)
    return _formulario(
        request,
        TurmaForm,
        partial(services.salvar_turma, objeto),
        titulo="Editar turma" if objeto else "Nova turma",
        aviso="Turma salva.",
        lista="cursos",
        inicial=_valores(objeto) or {"curso": request.GET.get("curso")},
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
        partial(services.salvar_refeitorio, objeto),
        titulo="Editar refeitório" if objeto else "Novo refeitório",
        aviso="Refeitório salvo.",
        lista="refeitorios",
        inicial=_valores(objeto),
    )


def _obter(modelo, pk):
    """Sem `pk`, a tela é de inclusão."""
    return None if pk is None else get_object_or_404(modelo, pk=pk)


def _valores(objeto):
    return model_to_dict(objeto) if objeto else None


def _formulario(request, form_class, salvar, *, titulo, aviso, lista, inicial=None):
    """Inclui ou edita. A recusa do serviço volta ao formulário com o que foi digitado."""
    form = form_class(request.POST if request.method == "POST" else None, initial=inicial)
    if form.is_valid():
        try:
            salvar(**form.cleaned_data)
        except services.MatriculaRepetida as erro:
            form.add_error(None, _caminho_para_o_aluno(erro))
        except RegraDeCadastro as erro:
            form.add_error(None, str(erro))
        else:
            messages.success(request, aviso)
            return redirect(lista)
    return render(
        request, "formulario.html", {"form": form, "titulo": titulo, "lista": lista}
    )


def _caminho_para_o_aluno(erro):
    return format_html(
        '{} <a class="alert-link nome" href="{}">Abrir {}{}</a>',
        str(erro),
        reverse("aluno", args=[erro.aluno.pk]),
        erro.aluno.nome,
        "" if erro.aluno.ativo else " (inativo)",
    )
