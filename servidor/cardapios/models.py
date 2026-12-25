from django.db import models
from django.db.models.functions import Lower

from refeicoes.models import Refeicao


class Foto(models.Model):
    arquivo = models.FileField()
    descricao = models.CharField(max_length=200)
    # SHA-256 em hexadecimal da imagem gravada. Dá nome ao arquivo.
    resumo = models.CharField(max_length=64)
    ativo = models.BooleanField(default=True)

    class Meta:
        ordering = ["descricao"]
        constraints = [
            models.UniqueConstraint(fields=["resumo"], name="foto_resumo_unico"),
        ]


class Item(models.Model):
    nome = models.CharField(max_length=100)
    # Carne, frango e afins. O relatório de cardápio e adesão depende disso.
    principal = models.BooleanField(default=False)
    ativo = models.BooleanField(default=True)

    class Meta:
        ordering = ["nome"]
        constraints = [
            models.UniqueConstraint(Lower("nome"), name="item_nome_unico"),
        ]


class Cardapio(models.Model):
    data = models.DateField()
    refeicao = models.CharField(max_length=10, choices=Refeicao)
    foto = models.ForeignKey(Foto, on_delete=models.PROTECT, null=True, blank=True)
    # `update()` não passa por aqui: quem altera precisa usar `save()`.
    alterado_em = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["data", "refeicao"]
        constraints = [
            models.UniqueConstraint(
                fields=["data", "refeicao"], name="cardapio_unico_na_refeicao"
            ),
            models.CheckConstraint(
                condition=models.Q(refeicao__in=Refeicao.values),
                name="cardapio_refeicao_valida",
            ),
        ]


class ItemDoCardapio(models.Model):
    # Sem índice próprio: as restrições abaixo já começam pelo cardápio.
    cardapio = models.ForeignKey(
        Cardapio, on_delete=models.CASCADE, related_name="itens", db_index=False
    )
    item = models.ForeignKey(Item, on_delete=models.PROTECT)
    ordem = models.PositiveSmallIntegerField()

    class Meta:
        ordering = ["ordem"]
        constraints = [
            models.UniqueConstraint(
                fields=["cardapio", "item"], name="item_unico_no_cardapio"
            ),
            models.UniqueConstraint(
                fields=["cardapio", "ordem"], name="ordem_unica_no_cardapio"
            ),
        ]
