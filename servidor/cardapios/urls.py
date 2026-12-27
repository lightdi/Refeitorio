from datetime import date

from django.urls import path, re_path, register_converter

from cardapios import views
from refeicoes.models import Refeicao


class ConversorDeData:
    regex = "[0-9]{4}-[0-9]{2}-[0-9]{2}"
    to_python = staticmethod(date.fromisoformat)  # Data que não existe dá 404.
    to_url = staticmethod(str)


class ConversorDeRefeicao:
    regex = "|".join(Refeicao.values)
    to_python = to_url = staticmethod(str)


register_converter(ConversorDeData, "data")
register_converter(ConversorDeRefeicao, "refeicao")

urlpatterns = [
    path("cardapio/", views.cardapio, name="cardapio"),
    path("cardapio/copiar/", views.copiar_semana, name="copiar_semana"),
    path(
        "cardapio/<data:data>/<refeicao:refeicao>/",
        views.salvar_cardapio,
        name="salvar_cardapio",
    ),
    path(
        "cardapio/<data:data>/<refeicao:refeicao>/excluir/",
        views.excluir_cardapio,
        name="excluir_cardapio",
    ),
    path("cardapio/itens/", views.itens, name="itens"),
    path("cardapio/itens/novo/", views.item, name="item_novo"),
    path("cardapio/itens/<int:pk>/", views.item, name="item"),
    path("cardapio/fotos/", views.fotos, name="fotos"),
    path("cardapio/fotos/nova/", views.foto_nova, name="foto_nova"),
    path("cardapio/fotos/<int:pk>/", views.foto, name="foto"),
    re_path(
        r"^cardapio/fotos/arquivo/(?P<resumo>[0-9a-f]{64})\.jpg\Z",
        views.arquivo_da_foto,
        name="arquivo_da_foto",
    ),
]
