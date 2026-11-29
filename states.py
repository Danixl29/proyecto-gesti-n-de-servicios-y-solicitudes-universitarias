"""Patrón State: cada estado del ciclo de vida es una clase que conoce sus propias
transiciones válidas y quién está autorizado a ejecutarlas.

    REGISTRADA → ASIGNADA → EN_PROCESO → RESUELTA → CERRADA
         ↘ RECHAZADA                          ↘ REABIERTA → (ASIGNADA | EN_PROCESO)
"""
from abc import ABC

from accounts.models import Rol

from .models import Estado

GESTORES = {Rol.ADMINISTRADOR, Rol.SUPERVISOR}
ATIENDEN = {Rol.FUNCIONARIO, Rol.ADMINISTRADOR, Rol.SUPERVISOR}


class EstadoSolicitud(ABC):
    """Estado abstracto. Las subclases definen `codigo` y `transiciones` {destino: roles}."""

    codigo: str = ""
    transiciones: dict = {}
    modificable = True

    def destinos(self):
        return list(self.transiciones)

    def roles_autorizados(self, destino):
        return self.transiciones.get(destino, set())

    def puede_transicionar(self, destino, usuario, solicitud):
        """Verifica la transición, el rol y la pertenencia (responsable / solicitante)."""
        if destino not in self.transiciones:
            return False
        if usuario.rol not in self.transiciones[destino]:
            return False
        if usuario.rol == Rol.FUNCIONARIO and solicitud.responsable_id != usuario.id:
            return False
        if usuario.rol == Rol.ESTUDIANTE and solicitud.solicitante_id != usuario.id:
            return False
        return True

    def destinos_para(self, usuario, solicitud):
        return [d for d in self.transiciones if self.puede_transicionar(d, usuario, solicitud)]


class EstadoRegistrada(EstadoSolicitud):
    codigo = Estado.REGISTRADA
    transiciones = {Estado.ASIGNADA: GESTORES, Estado.RECHAZADA: GESTORES}


class EstadoAsignada(EstadoSolicitud):
    codigo = Estado.ASIGNADA
    transiciones = {Estado.EN_PROCESO: ATIENDEN, Estado.RECHAZADA: GESTORES}


class EstadoEnProceso(EstadoSolicitud):
    codigo = Estado.EN_PROCESO
    transiciones = {Estado.RESUELTA: ATIENDEN}


class EstadoResuelta(EstadoSolicitud):
    codigo = Estado.RESUELTA
    transiciones = {
        Estado.CERRADA: {Rol.ESTUDIANTE, Rol.FUNCIONARIO, Rol.SUPERVISOR, Rol.ADMINISTRADOR},
        Estado.REABIERTA: {Rol.ESTUDIANTE, Rol.SUPERVISOR, Rol.ADMINISTRADOR},
    }


class EstadoCerrada(EstadoSolicitud):
    """Una solicitud cerrada solo puede reabrirse mediante una reapertura autorizada."""
    codigo = Estado.CERRADA
    transiciones = {Estado.REABIERTA: GESTORES}
    modificable = False


class EstadoRechazada(EstadoSolicitud):
    codigo = Estado.RECHAZADA
    transiciones = {}
    modificable = False


class EstadoReabierta(EstadoSolicitud):
    codigo = Estado.REABIERTA
    transiciones = {Estado.ASIGNADA: GESTORES, Estado.EN_PROCESO: ATIENDEN}


_REGISTRO = {
    clase.codigo: clase()
    for clase in (
        EstadoRegistrada, EstadoAsignada, EstadoEnProceso, EstadoResuelta,
        EstadoCerrada, EstadoRechazada, EstadoReabierta,
    )
}


def estado_de(solicitud_o_codigo):
    """Fábrica: devuelve el objeto-estado correspondiente a una solicitud o a un código."""
    codigo = getattr(solicitud_o_codigo, "estado", solicitud_o_codigo)
    return _REGISTRO[codigo]
