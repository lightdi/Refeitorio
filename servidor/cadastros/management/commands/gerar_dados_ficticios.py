from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from cadastros.services import gerar_dados_ficticios


class Command(BaseCommand):
    help = "Enche o banco de desenvolvimento com dados inventados."

    def handle(self, *args, **options):
        if not settings.DEBUG:
            raise CommandError("Só roda no desenvolvimento, com DEPURAR=1.")

        totais = gerar_dados_ficticios()
        self.stdout.write(
            "Total no banco: {refeitorios} refeitórios, {cursos} cursos, "
            "{turmas} turmas e {alunos} alunos.".format(**totais)
        )
