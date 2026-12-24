from django.contrib.auth.models import AbstractUser
from django.db import models


class Usuario(AbstractUser):
    """Existe desde a primeira migração porque trocar o modelo depois é trabalhoso."""

    deve_trocar_senha = models.BooleanField(default=False)
