from django.urls import path

from config.views import saude

urlpatterns = [
    path("saude/", saude, name="saude"),
]
