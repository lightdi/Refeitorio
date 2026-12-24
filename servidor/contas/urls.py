from django.urls import path

from contas import views

urlpatterns = [
    path("", views.painel, name="painel"),
    path("entrar/", views.EntrarView.as_view(), name="entrar"),
    path("sair/", views.sair, name="sair"),
    path("senha/", views.SenhaView.as_view(), name="senha"),
    path("usuarios/", views.usuarios, name="usuarios"),
    path("usuarios/novo/", views.novo_usuario, name="novo_usuario"),
    path("usuarios/<int:pk>/", views.editar_usuario, name="editar_usuario"),
    path("usuarios/<int:pk>/senha/", views.redefinir_senha, name="redefinir_senha"),
]
