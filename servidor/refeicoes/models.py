from django.conf import settings
from django.db import models
from django.db.models.functions import Lower
from django.utils import timezone

from cadastros.models import Aluno, Refeitorio, Turma


class Refeicao(models.TextChoices):
    CAFE = "cafe", "Café"
    ALMOCO = "almoco", "Almoço"
    JANTA = "janta", "Janta"


class Tipo(models.TextChoices):
    PRESENCA = "presenca", "Presença"
    INTENCAO = "intencao", "Intenção"


class Resultado(models.TextChoices):
    ACEITO = "aceito", "Aceito"
    REPETIDO = "repetido", "Repetido"
    DESCARTADO = "descartado", "Descartado"


class Terminal(models.Model):
    nome = models.CharField(max_length=100)
    refeitorio = models.ForeignKey(Refeitorio, on_delete=models.PROTECT)
    # SHA-256 em hexadecimal. O token em si nunca é gravado.
    resumo_do_token = models.CharField(max_length=64, blank=True, default="")
    ativo = models.BooleanField(default=True)
    ultima_sincronizacao = models.DateTimeField(null=True, blank=True)
    # Só os da última sincronização.
    recusados = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ["nome"]
        constraints = [
            models.UniqueConstraint(Lower("nome"), name="terminal_nome_unico"),
        ]


class RegistroBase(models.Model):
    # Vem do terminal, por isso não tem valor padrão.
    id = models.UUIDField(primary_key=True)
    aluno = models.ForeignKey(Aluno, on_delete=models.PROTECT)
    # A do aluno no dia do registro, que pode não ser a atual.
    turma = models.ForeignKey(Turma, on_delete=models.PROTECT)
    # Sem índice: com dois refeitórios e dois terminais, não filtraria quase nada.
    refeitorio = models.ForeignKey(Refeitorio, on_delete=models.PROTECT, db_index=False)
    terminal = models.ForeignKey(Terminal, on_delete=models.PROTECT, db_index=False)
    data = models.DateField()
    refeicao = models.CharField(max_length=10, choices=Refeicao)
    tipo = models.CharField(max_length=10, choices=Tipo)
    vai_comer = models.BooleanField()
    registrado_em = models.DateTimeField()
    recebido_em = models.DateTimeField(default=timezone.now)

    class Meta:
        abstract = True
        constraints = [
            models.CheckConstraint(
                condition=models.Q(refeicao__in=Refeicao.values),
                name="%(class)s_refeicao_valida",
            ),
            models.CheckConstraint(
                condition=models.Q(tipo__in=Tipo.values),
                name="%(class)s_tipo_valido",
            ),
        ]


class Registro(RegistroBase):
    class Meta(RegistroBase.Meta):
        constraints = [
            *RegistroBase.Meta.constraints,
            # Começa pela data para servir também aos relatórios por período.
            models.UniqueConstraint(
                fields=["data", "refeicao", "tipo", "aluno"], name="registro_unico"
            ),
        ]


class RegistroIncerto(RegistroBase):
    """Registro com a data errada do aparelho, fora dos relatórios."""

    resolvido_em = models.DateTimeField(null=True, blank=True)
    resolvido_por = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True
    )
    resultado = models.CharField(
        max_length=10, choices=Resultado, blank=True, default=""
    )

    class Meta(RegistroBase.Meta):
        constraints = [
            *RegistroBase.Meta.constraints,
            models.CheckConstraint(
                condition=models.Q(
                    resolvido_em__isnull=True,
                    resolvido_por__isnull=True,
                    resultado="",
                )
                | models.Q(
                    resolvido_em__isnull=False,
                    resolvido_por__isnull=False,
                    resultado__in=Resultado.values,
                ),
                name="registroincerto_resolucao_completa",
            ),
        ]
