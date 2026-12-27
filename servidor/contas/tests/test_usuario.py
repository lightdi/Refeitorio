"""Spec 002: usuário do sistema."""

import pytest
from django.contrib.auth import get_user_model
from django.contrib.auth.models import AbstractUser


def test_ca08_modelo_de_usuario_e_o_de_contas(settings):
    assert settings.AUTH_USER_MODEL == "contas.Usuario"

    from contas.models import Usuario

    assert get_user_model() is Usuario


def test_ca08_usuario_herda_de_abstractuser_sem_campo_extra():
    from contas.models import Usuario

    def nomes(modelo):
        return {c.name for c in (*modelo._meta.fields, *modelo._meta.many_to_many)}

    assert issubclass(Usuario, AbstractUser)
    # Só estes dois: o primeiro vem do spec 007 e o segundo, do 019.
    novos = {"deve_trocar_senha", "acessos_encerrados"}
    assert nomes(Usuario) - {"id"} == nomes(AbstractUser) | novos


@pytest.mark.django_db
def test_ca08_usuario_e_gravado_e_lido_do_banco():
    from contas.models import Usuario

    Usuario.objects.create_user(username="usuario.exemplo", password="senha-ficticia-1")

    lido = get_user_model().objects.get(username="usuario.exemplo")
    assert isinstance(lido, Usuario)
    assert lido.check_password("senha-ficticia-1")
