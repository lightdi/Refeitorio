from django.conf import settings
from django.db import models
from django.db.models.functions import Lower

from cadastros.excecoes import ExclusaoProibida

MENSAGEM_EXCLUSAO = "Aluno não pode ser apagado. Deixe-o inativo."


class Refeitorio(models.Model):
    nome = models.CharField(max_length=100)
    ativo = models.BooleanField(default=True)

    class Meta:
        ordering = ["nome"]
        constraints = [
            models.UniqueConstraint(Lower("nome"), name="refeitorio_nome_unico"),
        ]


class Curso(models.Model):
    nome = models.CharField(max_length=100)
    ativo = models.BooleanField(default=True)

    class Meta:
        ordering = ["nome"]
        constraints = [
            models.UniqueConstraint(Lower("nome"), name="curso_nome_unico"),
        ]


class Turma(models.Model):
    curso = models.ForeignKey(Curso, on_delete=models.PROTECT)
    nome = models.CharField(max_length=100)
    ordem = models.IntegerField(default=0)
    ativa = models.BooleanField(default=True)

    class Meta:
        ordering = ["ordem", "nome"]
        constraints = [
            models.UniqueConstraint(
                "curso", Lower("nome"), name="turma_nome_unico_no_curso"
            ),
        ]


class AlunoQuerySet(models.QuerySet):
    def delete(self):
        raise ExclusaoProibida(MENSAGEM_EXCLUSAO)

    # Como no Django: não expõe delete() no manager nem deixa o template chamá-lo.
    delete.alters_data = True
    delete.queryset_only = True


class Aluno(models.Model):
    matricula = models.CharField(max_length=30, primary_key=True)
    nome = models.CharField(max_length=200)
    turma = models.ForeignKey(Turma, on_delete=models.PROTECT)
    ativo = models.BooleanField(default=True)

    objects = AlunoQuerySet.as_manager()

    class Meta:
        ordering = ["nome"]
        constraints = [
            models.CheckConstraint(
                condition=~models.Q(matricula=""), name="aluno_matricula_nao_vazia"
            ),
            models.UniqueConstraint(Lower("matricula"), name="aluno_matricula_unica"),
        ]

    def delete(self, *args, **kwargs):
        raise ExclusaoProibida(MENSAGEM_EXCLUSAO)

    delete.alters_data = True


class Importacao(models.Model):
    """Histórico de importações. Não guarda a planilha nem dado de aluno."""

    turma = models.ForeignKey(Turma, on_delete=models.PROTECT)
    modelo = models.CharField(max_length=50)
    usuario = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    quando = models.DateTimeField(auto_now_add=True)
    # Só números. Quem grava é que garante.
    totais = models.JSONField()
