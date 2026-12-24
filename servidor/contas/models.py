from django.contrib.auth.models import AbstractUser


class Usuario(AbstractUser):
    """Existe desde a primeira migração porque trocar o modelo depois é trabalhoso."""
