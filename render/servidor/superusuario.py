"""Cria o superusuário só se faltar: a senha de quem já existe não muda."""

import os

from contas.models import Usuario

nome = Usuario.normalize_username(os.environ["ADMIN_USUARIO"])
if not Usuario.objects.filter(username=nome).exists():
    Usuario.objects.create_superuser(nome, password=os.environ["ADMIN_SENHA"])
