from django.contrib.auth.models import AbstractUser
from django.db import models


class Usuario(AbstractUser):
    """Existe desde a primeira migração porque trocar o modelo depois é trabalhoso."""

    deve_trocar_senha = models.BooleanField(default=False)
    # Sobe a cada inativação, para as sessões abertas até ali não valerem mais.
    acessos_encerrados = models.PositiveIntegerField(default=0)

    def _get_session_auth_hash(self, secret=None):
        """A sessão só vale enquanto a senha e o contador forem os da entrada."""
        resumo = super()._get_session_auth_hash(secret=secret)
        return f"{resumo}.{self.acessos_encerrados}"
