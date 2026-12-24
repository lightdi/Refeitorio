"""Só conferem o tipo de cada campo. As regras ficam em `cadastros.services`."""

from django import forms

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
