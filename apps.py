from django.apps import AppConfig


class SolicitudesConfig(AppConfig):
    name = "solicitudes"
    verbose_name = "Solicitudes"

    def ready(self):
        from . import eventos

        eventos.registrar_observadores_por_defecto()
