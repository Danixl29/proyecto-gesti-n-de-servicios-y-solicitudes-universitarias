from django.urls import path

from . import views

urlpatterns = [
    path("", views.dashboard, name="dashboard"),
    path("solicitudes/", views.solicitud_lista, name="solicitud_lista"),
    path("solicitudes/nueva/", views.solicitud_crear, name="solicitud_crear"),
    path("solicitudes/<int:pk>/", views.solicitud_detalle, name="solicitud_detalle"),
    path("solicitudes/<int:pk>/asignar/", views.solicitud_asignar, name="solicitud_asignar"),
    path("solicitudes/<int:pk>/estado/", views.solicitud_cambiar_estado, name="solicitud_cambiar_estado"),
    path("solicitudes/<int:pk>/observar/", views.solicitud_observar, name="solicitud_observar"),
    path("notificaciones/", views.notificacion_lista, name="notificacion_lista"),
    path("notificaciones/<int:pk>/leer/", views.notificacion_leer, name="notificacion_leer"),
    path("notificaciones/leer-todas/", views.notificacion_leer_todas, name="notificacion_leer_todas"),
    path("categorias/", views.categoria_lista, name="categoria_lista"),
    path("categorias/nueva/", views.categoria_crear, name="categoria_crear"),
    path("categorias/<int:pk>/editar/", views.categoria_editar, name="categoria_editar"),
    path("categorias/<int:pk>/alternar/", views.categoria_alternar, name="categoria_alternar"),
]
