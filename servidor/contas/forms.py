from django import forms
from django.contrib.auth import authenticate, get_user_model
from django.contrib.auth.forms import UsernameField
from django.contrib.auth.password_validation import (
    password_validators_help_text_html,
    validate_password,
)
from django.core.exceptions import ValidationError

from contas.perfis import ALUNOS, CARDAPIO
from contas.services import login_gravado

O_QUE_PODE_FAZER = {
    CARDAPIO: "Cardápio, fotos e totais dos relatórios",
    ALUNOS: "Turmas, importação e todos os relatórios",
}


def _campo_de_senha(rotulo, autocomplete, **opcoes):
    return forms.CharField(
        label=rotulo,
        strip=False,
        widget=forms.PasswordInput(
            attrs={"class": "form-control", "autocomplete": autocomplete}
        ),
        **opcoes,
    )


class EntrarForm(forms.Form):
    usuario = UsernameField(
        label="Usuário",
        widget=forms.TextInput(attrs={"class": "form-control", "autofocus": True}),
    )
    senha = _campo_de_senha("Senha", "current-password")

    def __init__(self, request, *args, **kwargs):
        self.request = request
        self._pessoa = None
        super().__init__(*args, **kwargs)

    def clean(self):
        dados = super().clean()
        if not self.errors:
            # Devolve None também para o inativo: a mensagem não revela quem existe.
            self._pessoa = authenticate(
                self.request,
                username=login_gravado(dados["usuario"]),
                password=dados["senha"],
            )
            if self._pessoa is None:
                raise ValidationError("Usuário ou senha incorretos.")
        return dados

    def get_user(self):
        return self._pessoa


class TrocarSenhaForm(forms.Form):
    senha_atual = _campo_de_senha("Senha atual", "current-password")
    senha_nova = _campo_de_senha(
        "Senha nova", "new-password", help_text=password_validators_help_text_html()
    )
    senha_nova2 = _campo_de_senha("Repita a senha nova", "new-password")

    def __init__(self, user, *args, **kwargs):
        self.user = user
        super().__init__(*args, **kwargs)

    def clean_senha_atual(self):
        senha = self.cleaned_data["senha_atual"]
        if not self.user.check_password(senha):
            raise ValidationError("A senha atual está incorreta.")
        return senha

    def clean_senha_nova(self):
        senha = self.cleaned_data["senha_nova"]
        # `senha_atual` só está aqui se estiver certa.
        if senha == self.cleaned_data.get("senha_atual"):
            raise ValidationError("A senha nova precisa ser diferente da atual.")
        validate_password(senha, self.user)
        return senha

    def clean_senha_nova2(self):
        senha = self.cleaned_data["senha_nova2"]
        # Compara com o que foi digitado: `senha_nova` pode ter sido recusada.
        if senha != self["senha_nova"].data:
            raise ValidationError("As duas senhas novas não são iguais.")
        return senha

    def save(self):
        self.user.set_password(self.cleaned_data["senha_nova"])
        self.user.deve_trocar_senha = False
        self.user.save(update_fields=["password", "deve_trocar_senha"])


def _caixa(rotulo):
    return forms.BooleanField(
        label=rotulo,
        required=False,
        widget=forms.CheckboxInput(attrs={"class": "form-check-input"}),
    )


class EditarUsuarioForm(forms.Form):
    nome = forms.CharField(
        label="Nome",
        max_length=150,
        widget=forms.TextInput(attrs={"class": "form-control", "autocomplete": "off"}),
    )
    # Pode vir vazio: quem decide se falta perfil é o serviço.
    perfis = forms.MultipleChoiceField(
        label="Perfis",
        required=False,
        choices=list(O_QUE_PODE_FAZER.items()),
        widget=forms.CheckboxSelectMultiple(attrs={"class": "form-check-input"}),
    )
    superusuario = _caixa("Superusuário")
    ativo = _caixa("Ativo")


class NovoUsuarioForm(EditarUsuarioForm):
    ativo = None
    login = UsernameField(
        label="Login",
        max_length=150,
        validators=[get_user_model().username_validator],
        help_text="Letras, números e os sinais @ . + - _. Não muda depois de criado.",
        widget=forms.TextInput(attrs={"class": "form-control", "autocomplete": "off"}),
    )
