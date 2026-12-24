from django.urls import path

from contas import views

urlpatterns = [
    path("", views.painel, name="painel"),
    path("entrar/", views.EntrarView.as_view(), name="entrar"),
    path("sair/", views.sair, name="sair"),
    path("senha/", views.SenhaView.as_view(), name="senha"),
]
