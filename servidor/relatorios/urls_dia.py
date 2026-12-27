from django.urls import path

from relatorios import views_dia

urlpatterns = [
    path("almocos/", views_dia.quem_almocou, name="quem_almocou"),
    path("almocos/excel/", views_dia.quem_almocou_excel, name="quem_almocou_excel"),
]
