"""Só conferem o tipo de cada campo. As regras ficam em `refeicoes.services`."""

from django import forms
from django.db.models import Q

from cadastros.forms import RefeitorioForm
from cadastros.models import Refeitorio


class CampoRefeitorio(forms.ModelChoiceField):
    def label_from_instance(self, refeitorio):
        return refeitorio.nome if refeitorio.ativo else f"{refeitorio.nome} (inativo)"


class TerminalForm(RefeitorioForm):
    """O nome e a situação são os mesmos do cadastro de refeitório."""

    refeitorio = CampoRefeitorio(
        label="Refeitório",
        queryset=Refeitorio.objects.none(),
        empty_label="Escolha o refeitório",
        widget=forms.Select(attrs={"class": "form-control form-select"}),
    )
    field_order = ["nome", "refeitorio", "ativo"]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # O refeitório inativo só aparece para o terminal que já está nele.
        self.fields["refeitorio"].queryset = Refeitorio.objects.filter(
            Q(ativo=True) | Q(pk=self.initial.get("refeitorio"))
        ).order_by("nome")
        self.fields["ativo"].help_text = (
            "Desmarcado, o terminal para de sincronizar. O histórico e o token ficam."
        )
