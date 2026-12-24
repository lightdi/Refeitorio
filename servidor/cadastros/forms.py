"""Só conferem o tipo de cada campo. As regras ficam em `cadastros.services`."""

from django import forms
from django.db.models import Q

from cadastros.models import Curso, Turma

AJUDA_INATIVO = "Desmarcado, some das listas de escolha e mantém o histórico."


def _campo_nome():
    # Sem limite aqui: ele vale para o nome já limpo, no serviço.
    return forms.CharField(
        label="Nome",
        widget=forms.TextInput(attrs={"class": "form-control", "autocomplete": "off"}),
    )


def _campo_situacao(rotulo):
    return forms.BooleanField(
        label=rotulo, required=False, initial=True, help_text=AJUDA_INATIVO
    )


class CampoCurso(forms.ModelChoiceField):
    def label_from_instance(self, curso):
        return curso.nome if curso.ativo else f"{curso.nome} (inativo)"


class CampoTurma(forms.ModelChoiceField):
    def label_from_instance(self, turma):
        rotulo = f"{turma.curso.nome}: {turma.nome}"
        return rotulo if turma.ativa else f"{rotulo} (inativa)"


class RefeitorioForm(forms.Form):
    nome = _campo_nome()
    ativo = _campo_situacao("Ativo")


class CursoForm(forms.Form):
    nome = _campo_nome()
    ativo = _campo_situacao("Ativo")


class TurmaForm(forms.Form):
    # Mostra também o curso inativo, porque a turma inativa pode ficar nele.
    curso = CampoCurso(
        label="Curso",
        queryset=Curso.objects.order_by("nome"),
        empty_label="Escolha o curso",
        widget=forms.Select(attrs={"class": "form-control form-select"}),
    )
    nome = _campo_nome()
    ordem = forms.IntegerField(
        label="Ordem",
        initial=0,
        help_text="Posição da turma na lista do curso, da menor para a maior.",
        validators=Turma._meta.get_field("ordem").validators,
        widget=forms.NumberInput(attrs={"class": "form-control"}),
    )
    ativa = _campo_situacao("Ativa")


class AlunoForm(forms.Form):
    """Ao editar, sem a matrícula, que não muda."""

    nome = _campo_nome()
    turma = CampoTurma(
        label="Turma",
        queryset=Turma.objects.none(),
        empty_label="Escolha a turma",
        widget=forms.Select(attrs={"class": "form-control form-select"}),
    )
    ativo = _campo_situacao("Ativo")

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # A turma inativa só aparece para o aluno que já está nela.
        self.fields["turma"].queryset = (
            Turma.objects.filter(Q(ativa=True) | Q(pk=self.initial.get("turma")))
            .select_related("curso")
            .order_by("curso__nome", "ordem", "nome")
        )


class AlunoNovoForm(AlunoForm):
    matricula = forms.CharField(
        label="Matrícula",
        help_text="Só letras e números, com os zeros do começo. Não muda depois de salva.",
        widget=forms.TextInput(attrs={"class": "form-control", "autocomplete": "off"}),
    )
    ativo = None
    field_order = ["matricula"]
