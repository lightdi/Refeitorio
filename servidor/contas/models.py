from django.contrib.auth.models import AbstractUser
from django.db import models


class Usuario(AbstractUser):
    """Existe desde a primeira migração porque trocar o modelo depois é trabalhoso."""

    deve_trocar_senha = models.BooleanField(default=False)

    def _get_session_auth_hash(self, secret=None):
        """A sessão só vale enquanto a senha e o `date_joined` forem os da entrada.

        `date_joined` é o início do acesso atual: inativar a pessoa o renova.
        """
        resumo = super()._get_session_auth_hash(secret=secret)
        return f"{resumo}.{self.date_joined.timestamp()}"
