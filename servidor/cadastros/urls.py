from django.urls import path

from cadastros import views

urlpatterns = [
    path("alunos/", views.alunos, name="alunos"),
    path("alunos/novo/", views.aluno_novo, name="aluno_novo"),
    path("alunos/importar/", views.importar, name="importar"),
    path("alunos/importar/previa/", views.previa, name="previa"),
    # `path` porque uma matrícula antiga pode ter barra. Deixe esta rota por último.
    path("alunos/<path:matricula>/", views.aluno, name="aluno"),
    path("cursos/", views.cursos, name="cursos"),
    path("cursos/novo/", views.curso, name="curso_novo"),
    path("cursos/<int:pk>/", views.curso, name="curso"),
    path("turmas/nova/", views.turma, name="turma_nova"),
    path("turmas/<int:pk>/", views.turma, name="turma"),
    path("refeitorios/", views.refeitorios, name="refeitorios"),
    path("refeitorios/novo/", views.refeitorio, name="refeitorio_novo"),
    path("refeitorios/<int:pk>/", views.refeitorio, name="refeitorio"),
]
