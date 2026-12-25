from django.urls import path

from refeicoes import views

urlpatterns = [
    path("almocos-sem-data/", views.almocos_sem_data, name="almocos_sem_data"),
    path("terminais/", views.terminais, name="terminais"),
    path("terminais/novo/", views.terminal, name="terminal_novo"),
    path("terminais/<int:pk>/", views.terminal, name="terminal"),
    path("terminais/<int:pk>/gerar-token/", views.gerar_token, name="gerar_token"),
    path("terminais/<int:pk>/revogar-token/", views.revogar_token, name="revogar_token"),
]
