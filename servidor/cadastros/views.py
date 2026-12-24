import io
from dataclasses import astuple
from datetime import datetime, timedelta
from functools import partial

from django.contrib import messages
from django.core.files.uploadedfile import InMemoryUploadedFile
from django.core.files.uploadhandler import FileUploadHandler, SkipFile
from django.core.paginator import Paginator
from django.forms.models import model_to_dict
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.html import format_html
from django.views.decorators.csrf import csrf_exempt, csrf_protect

from cadastros import services
from cadastros.excecoes import RegraDeCadastro
from cadastros.forms import (
    AlunoForm,
    AlunoNovoForm,
    CursoForm,
    ImportarForm,
    RefeitorioForm,
    TurmaForm,
)
from cadastros.models import Aluno, Curso, Refeitorio, Turma
from cadastros.planilhas import (
    MODELOS,
    TAMANHO_MAXIMO,
    LinhaAluno,
    PlanilhaInvalida,
    PlanilhaLida,
    ler_planilha,
)
from contas.perfis import ALUNOS, exige_perfil

ALUNOS_POR_PAGINA = 50
SITUACOES = {"ativos": "Ativos", "inativos": "Inativos", "todos": "Todos"}

# Só matrícula e nome ficam na sessão, e por pouco tempo.
PREVIA_NA_SESSAO = "previa_da_importacao"
PRAZO_DA_PREVIA = timedelta(minutes=30)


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


# Importação


class ArquivoSoEmMemoria(FileUploadHandler):
    """Nunca grava em disco, qualquer que seja o tamanho, como o Django faria.

    Guarda o bastante para `ler_planilha` ver que passou do limite, e descarta o resto.
    Do segundo arquivo em diante, descarta tudo e só anota em `mais_de_um`.
    """

    conteudo = None
    mais_de_um = False

    def new_file(self, *args, **kwargs):
        if self.conteudo is not None:
            self.mais_de_um = True
            raise SkipFile
        super().new_file(*args, **kwargs)
        self.conteudo = io.BytesIO()

    def receive_data_chunk(self, raw_data, start):
        self.conteudo.write(raw_data[: TAMANHO_MAXIMO + 1 - self.conteudo.tell()])

    def file_complete(self, file_size):
        self.conteudo.seek(0)
        return InMemoryUploadedFile(
            self.conteudo,
            self.field_name,
            self.file_name,
            self.content_type,
            file_size,
            self.charset,
            self.content_type_extra,
        )


# O CSRF lê o formulário, e depois disso não dá mais para trocar quem recebe o arquivo.
# Por isso a conferência sai daqui e acontece em `_importar`.
@csrf_exempt
@exige_perfil(ALUNOS)
def importar(request):
    request.upload_handlers = [ArquivoSoEmMemoria(request)]
    return _importar(request)


@csrf_protect
def _importar(request):
    _previa_guardada(request)  # Tira da sessão a que venceu.
    enviado = request.method == "POST"
    form = ImportarForm(*([request.POST, request.FILES] if enviado else []))
    erros = []
    # Só vale depois de ler `request.POST`, aqui em cima.
    if request.upload_handlers[0].mais_de_um:
        erros = ["Envie um arquivo só."]
    elif form.is_valid():
        turma, modelo = form.cleaned_data["turma"], form.cleaned_data["modelo"]
        try:
            planilha = ler_planilha(form.cleaned_data["planilha"], modelo)
            services.calcular_previa(turma, planilha)
        except PlanilhaInvalida as erro:
            erros = erro.erros
        except RegraDeCadastro as erro:
            erros = [str(erro)]
        else:
            _guardar_previa(request, turma, modelo, planilha)
            return redirect("previa")
    return render(request, "cadastros/importar.html", {"form": form, "erros": erros})


@exige_perfil(ALUNOS)
def previa(request):
    guardada = _previa_guardada(request)
    if guardada is None:
        return redirect("importar")
    turma, modelo, planilha = guardada
    acao = request.POST.get("acao")

    if acao == "cancelar":
        del request.session[PREVIA_NA_SESSAO]
        messages.success(request, "Importação cancelada. Nada foi gravado.")
        return redirect("alunos")

    # Na recusa, a sessão não é regravada: um clique duplo devolveria a ela os nomes que
    # o primeiro clique acabou de tirar.
    recusa = None
    if acao == "confirmar":
        try:
            importacao = services.importar(
                turma,
                planilha,
                modelo,
                request.user,
                request.POST.get("assinatura", ""),
                confirmou_inativos="confirmou_inativos" in request.POST,
            )
        except (PlanilhaInvalida, RegraDeCadastro) as erro:
            recusa = str(erro)
        else:
            del request.session[PREVIA_NA_SESSAO]
            messages.success(request, _resultado(turma, importacao.totais))
            return redirect("alunos")

    try:
        calculada = services.calcular_previa(turma, planilha)
    except (PlanilhaInvalida, RegraDeCadastro) as erro:
        # A turma mudou desde o envio, e esta prévia não serve mais.
        del request.session[PREVIA_NA_SESSAO]
        messages.error(request, str(erro))
        return redirect("importar")
    return render(
        request,
        "cadastros/previa.html",
        {
            "previa": calculada,
            "mudancas": [
                ("Aluno novo", calculada.novos),
                ("Vem de", calculada.de_outra_turma),
                ("Volta a ficar ativo", calculada.reativados),
                ("Nome corrigido", calculada.atualizados),
                ("Não está na planilha: fica inativo", calculada.inativados),
            ],
            "turma": turma,
            "modelo": MODELOS[modelo].nome,
            "recusa": recusa,
        },
    )


def _guardar_previa(request, turma, modelo, planilha):
    request.session[PREVIA_NA_SESSAO] = {
        "quando": timezone.now().isoformat(),
        "turma": turma.pk,
        "modelo": modelo,
        "turma_da_planilha": planilha.turma,
        "linhas": [astuple(linha) for linha in planilha.linhas],
    }


def _previa_guardada(request):
    """Devolve turma, modelo e planilha, ou None. A vencida sai da sessão."""
    guardada = request.session.get(PREVIA_NA_SESSAO)
    if guardada is None:
        return None
    if timezone.now() - datetime.fromisoformat(guardada["quando"]) >= PRAZO_DA_PREVIA:
        del request.session[PREVIA_NA_SESSAO]
        return None
    turma = Turma.objects.select_related("curso").get(pk=guardada["turma"])
    linhas = [LinhaAluno(*linha) for linha in guardada["linhas"]]
    planilha = PlanilhaLida(linhas=linhas, turma=guardada["turma_da_planilha"])
    return turma, guardada["modelo"], planilha


def _resultado(turma, totais):
    rotulos = {
        "novos": "novos",
        "de_outra_turma": "de outra turma",
        "reativados": "reativados",
        "atualizados": "com nome corrigido",
        "sem_mudanca": "sem mudança",
        "inativados": "inativados",
    }
    contagem = ", ".join(f"{rotulo}: {totais[c]}" for c, rotulo in rotulos.items())
    return f"Importação de {services.nome_com_curso(turma)} concluída. Alunos {contagem}."
