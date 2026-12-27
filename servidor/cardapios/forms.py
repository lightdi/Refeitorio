"""Só conferem o tipo de cada campo. As regras ficam em `cardapios.services`."""

from django import forms

AJUDA_INATIVO = "Desmarcado, some das listas de escolha e continua nos cardápios antigos."


def _campo_texto(rotulo, ajuda=""):
    # Sem limite aqui: ele vale para o texto já limpo, no serviço.
    return forms.CharField(
        label=rotulo,
        help_text=ajuda,
        widget=forms.TextInput(attrs={"class": "form-control", "autocomplete": "off"}),
    )


def _campo_ativo(rotulo):
    return forms.BooleanField(
        label=rotulo, required=False, initial=True, help_text=AJUDA_INATIVO
    )


class ItemForm(forms.Form):
    nome = _campo_texto("Nome")
    principal = forms.BooleanField(
        label="Prato principal",
        required=False,
        help_text="Marque carne, frango e afins. Os relatórios usam esta marca.",
    )
    ativo = _campo_ativo("Ativo")


class FotoNovaForm(forms.Form):
    descricao = _campo_texto("Descrição", "O prato que aparece na foto.")
    arquivo = forms.FileField(
        label="Foto",
        help_text="Arquivo JPEG, PNG ou WebP, de até 10 MB e 40 megapixels.",
        widget=forms.FileInput(
            attrs={"class": "form-control", "accept": "image/jpeg,image/png,image/webp"}
        ),
    )


class FotoForm(forms.Form):
    """Ao editar, sem o arquivo, que não muda."""

    descricao = _campo_texto("Descrição", "O prato que aparece na foto.")
    ativo = _campo_ativo("Ativa")
