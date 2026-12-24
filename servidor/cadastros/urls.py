from django.urls import path

from cadastros import views

urlpatterns = [
    path("cursos/", views.cursos, name="cursos"),
    path("cursos/novo/", views.curso, name="curso_novo"),
    path("cursos/<int:pk>/", views.curso, name="curso"),
    path("turmas/nova/", views.turma, name="turma_nova"),
    path("turmas/<int:pk>/", views.turma, name="turma"),
    path("refeitorios/", views.refeitorios, name="refeitorios"),
    path("refeitorios/novo/", views.refeitorio, name="refeitorio_novo"),
    path("refeitorios/<int:pk>/", views.refeitorio, name="refeitorio"),
]
