from django.urls import include, path, re_path

from config.views import saude
from refeicoes import api

urlpatterns = [
    path("saude/", saude, name="saude"),
    path("api/v1/hora", api.hora, name="api_hora"),
    path("api/v1/sincronizar", api.sincronizar, name="api_sincronizar"),
    re_path(
        r"^api/v1/fotos/(?P<resumo>[0-9a-f]{64})\.jpg\Z", api.foto, name="api_foto"
    ),
    # Por último na API: para o terminal, até o 404 é JSON.
    re_path(r"^api/", api.nao_encontrado),
    path("", include("contas.urls")),
    path("", include("cadastros.urls")),
    path("", include("cardapios.urls")),
    path("", include("refeicoes.urls")),
    path("", include("relatorios.urls_dia")),
    path("", include("relatorios.urls")),
]
