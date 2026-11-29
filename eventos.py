"""Patrón Observer: los servicios publican eventos de dominio y los observadores
(notificación interna, correo opcional) reaccionan sin acoplarse al servicio."""
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Optional

from django.conf import settings
from django.core.mail import send_mail

from accounts.models import Rol, Usuario


class TipoEvento:
    REGISTRADA = "REGISTRADA"
    ASIGNADA = "ASIGNADA"
    ESTADO = "ESTADO"
    OBSERVACION = "OBSERVACION"


@dataclass
class Evento:
    tipo: str
    solicitud: object
    actor: object
    detalle: str = ""
    extra: dict = field(default_factory=dict)


class Observador(ABC):
    @abstractmethod
    def actualizar(self, evento: Evento) -> None: ...


class Sujeto:
    """Publicador de eventos (Subject)."""

    def __init__(self):
        self._observadores: list[Observador] = []

    def suscribir(self, observador: Observador):
        if not any(type(o) is type(observador) for o in self._observadores):
            self._observadores.append(observador)

    def desuscribir(self, observador: Observador):
        self._observadores.remove(observador)

    def notificar(self, evento: Evento):
        for observador in list(self._observadores):
            observador.actualizar(evento)


def mensaje_de(evento: Evento) -> str:
    codigo = evento.solicitud.codigo
    if evento.tipo == TipoEvento.REGISTRADA:
        return f"Nueva solicitud {codigo} registrada: {evento.solicitud.titulo}."
    if evento.tipo == TipoEvento.ASIGNADA:
        return f"La solicitud {codigo} fue asignada a {evento.solicitud.responsable.nombre_completo}."
    if evento.tipo == TipoEvento.OBSERVACION:
        return f"Nueva observación de {evento.actor.nombre_completo} en la solicitud {codigo}."
    return f"La solicitud {codigo} cambió a «{evento.solicitud.get_estado_display()}»."


def destinatarios_de(evento: Evento) -> list[Usuario]:
    """Quién debe enterarse de cada evento (el actor nunca se notifica a sí mismo)."""
    s = evento.solicitud
    receptores = {}
    if evento.tipo == TipoEvento.REGISTRADA:
        for u in Usuario.objects.filter(rol__in=[Rol.SUPERVISOR, Rol.ADMINISTRADOR], is_active=True):
            receptores[u.pk] = u
    receptores[s.solicitante_id] = s.solicitante
    if s.responsable_id:
        receptores[s.responsable_id] = s.responsable
    receptores.pop(evento.actor.pk, None)
    return list(receptores.values())


class NotificadorInterno(Observador):
    def actualizar(self, evento: Evento) -> None:
        from .models import Notificacion

        texto = mensaje_de(evento)
        Notificacion.objects.bulk_create([
            Notificacion(destinatario=u, solicitud=evento.solicitud, mensaje=texto)
            for u in destinatarios_de(evento)
        ])


class NotificadorCorreo(Observador):
    """Opcional: solo envía correo si NOTIFICAR_POR_CORREO está activo."""

    def actualizar(self, evento: Evento) -> None:
        if not getattr(settings, "NOTIFICAR_POR_CORREO", False):
            return
        texto = mensaje_de(evento)
        for u in destinatarios_de(evento):
            if u.email:
                send_mail(f"Atiende+ · {evento.solicitud.codigo}", texto,
                          settings.DEFAULT_FROM_EMAIL, [u.email], fail_silently=True)


bus: Optional[Sujeto] = Sujeto()


def registrar_observadores_por_defecto():
    bus.suscribir(NotificadorInterno())
    bus.suscribir(NotificadorCorreo())
