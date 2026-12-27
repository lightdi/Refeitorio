"""Usado só pelo pytest: dispensa CHAVE_SECRETA no ambiente."""

import os

os.environ.setdefault("CHAVE_SECRETA", "so-para-teste")

from config.settings import *  # noqa: E402,F403

# O embaralhamento de senha de produção é lento de propósito. Nos testes, usa um rápido.
PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]
