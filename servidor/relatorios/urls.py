from django.urls import path

from relatorios import views

urlpatterns = [
    path("relatorios/", views.relatorios, name="relatorios"),
    path("relatorios/excel/", views.relatorios_excel, name="relatorios_excel"),
]
