from django.urls import path, re_path

from cardapios import views

urlpatterns = [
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
