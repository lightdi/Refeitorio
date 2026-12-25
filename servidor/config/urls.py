from django.urls import include, path

from config.views import saude

urlpatterns = [
    path("saude/", saude, name="saude"),
    path("", include("contas.urls")),
    path("", include("cadastros.urls")),
    path("", include("cardapios.urls")),
    path("", include("refeicoes.urls")),
]
