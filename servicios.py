"""Capa de servicios: aquí viven las reglas de negocio. Las vistas solo orquestan."""
from django.db import transaction
from django.utils import timezone

from accounts.models import Rol, Usuario

from .eventos import Evento, TipoEvento, bus
from .models import Estado, Movimiento, Observacion, Solicitud
from .states import estado_de


class ReglaNegocioError(Exception):
    """Se intentó una operación que viola una regla de negocio."""


def _exigir_texto(valor, mensaje, minimo=1):
    if not valor or len(valor.strip()) < minimo:
        raise ReglaNegocioError(mensaje)
    return valor.strip()


@transaction.atomic
def registrar_solicitud(usuario, *, categoria, titulo, descripcion, prioridad, canal="WEB",
                        solicitante=None):
    """RN-01 solo usuario autenticado; RN-02 categoría obligatoria; RN-03 estado inicial Registrada.

    Estudiantes registran a su nombre. Administrador/Supervisor pueden registrar en nombre
    de un solicitante (canales de correo, mensajería o atención presencial).
    """
    if usuario is None or not usuario.is_authenticated or not usuario.is_active:
        raise ReglaNegocioError("Solo un usuario autenticado puede registrar solicitudes.")
    if usuario.rol == Rol.ESTUDIANTE:
        solicitante = usuario
    elif usuario.es_gestor:
        if solicitante is None:
            raise ReglaNegocioError("Debes indicar el solicitante en cuyo nombre se registra.")
    else:
        raise ReglaNegocioError("Tu rol no puede registrar solicitudes.")
    if categoria is None:
        raise ReglaNegocioError("Toda solicitud debe estar asociada a una categoría.")
    if not categoria.activa:
        raise ReglaNegocioError("La categoría seleccionada está inactiva.")
    titulo = _exigir_texto(titulo, "El título es obligatorio.")
    descripcion = _exigir_texto(descripcion, "La descripción debe tener al menos 10 caracteres.", 10)

    solicitud = Solicitud.objects.create(
        solicitante=solicitante, categoria=categoria, titulo=titulo,
        descripcion=descripcion, prioridad=prioridad, canal=canal, estado=Estado.REGISTRADA,
    )
    Movimiento.objects.create(
        solicitud=solicitud, tipo=Movimiento.Tipo.REGISTRO, estado_anterior="",
        estado_nuevo=Estado.REGISTRADA, usuario=usuario,
        motivo=f"Solicitud registrada por {usuario.nombre_completo} (canal: {solicitud.get_canal_display()}).",
    )
    bus.notificar(Evento(TipoEvento.REGISTRADA, solicitud, usuario))
    return solicitud


@transaction.atomic
def asignar_responsable(usuario, solicitud, responsable, motivo=""):
    """RN-05 solo un usuario autorizado asigna o reasigna. La primera asignación pasa a ASIGNADA."""
    if not usuario.es_gestor:
        raise ReglaNegocioError("Solo el administrador o el supervisor pueden asignar responsables.")
    if not solicitud.es_modificable:
        raise ReglaNegocioError("Una solicitud cerrada o rechazada no puede modificarse.")
    if solicitud.estado == Estado.RESUELTA:
        raise ReglaNegocioError("Una solicitud resuelta no admite reasignación; debe cerrarse o reabrirse.")
    if responsable is None or responsable.rol != Rol.FUNCIONARIO or not responsable.is_active:
        raise ReglaNegocioError("El responsable debe ser un funcionario activo.")

    anterior = solicitud.estado
    reasignacion = solicitud.responsable_id is not None
    solicitud.responsable = responsable
    solicitud.estado = Estado.ASIGNADA
    solicitud.save(update_fields=["responsable", "estado"])
    texto = f"{'Reasignada' if reasignacion else 'Asignada'} a {responsable.nombre_completo}."
    if (motivo or "").strip():
        texto += f" Motivo: {motivo.strip()}"
    Movimiento.objects.create(
        solicitud=solicitud, tipo=Movimiento.Tipo.ASIGNACION, estado_anterior=anterior,
        estado_nuevo=Estado.ASIGNADA, usuario=usuario, motivo=texto,
    )
    bus.notificar(Evento(TipoEvento.ASIGNADA, solicitud, usuario))
    return solicitud


@transaction.atomic
def cambiar_estado(usuario, solicitud, destino, *, motivo="", solucion=""):
    """RN-04..RN-08: valida la transición con el patrón State y registra el movimiento."""
    actual = estado_de(solicitud)
    if destino == Estado.ASIGNADA:
        raise ReglaNegocioError("Para asignar un responsable usa la acción «Asignar».")
    if not actual.modificable and destino not in actual.destinos():
        raise ReglaNegocioError("Una solicitud cerrada o rechazada no puede modificarse, "
                                "salvo mediante una reapertura autorizada.")
    if destino not in actual.destinos():
        raise ReglaNegocioError(
            f"Transición no permitida: de «{solicitud.get_estado_display()}» "
            f"a «{Estado(destino).label}»."
        )
    if not actual.puede_transicionar(destino, usuario, solicitud):
        raise ReglaNegocioError("No tienes autorización para realizar este cambio de estado.")

    motivo = (motivo or "").strip()
    if destino == Estado.RESUELTA:
        solucion = _exigir_texto(
            solucion, "Para marcar la solicitud como Resuelta debes registrar la solución aplicada "
                      "(mínimo 10 caracteres).", 10)
        solicitud.solucion = solucion
        solicitud.fecha_resolucion = timezone.now()
        motivo = motivo or f"Solución registrada: {solucion}"
    else:
        motivo = _exigir_texto(motivo, "Debes indicar el motivo o la observación del cambio de estado.")

    anterior = solicitud.estado
    solicitud.estado = destino
    if destino == Estado.CERRADA:
        solicitud.fecha_cierre = timezone.now()
    if destino == Estado.REABIERTA:
        solicitud.fecha_cierre = None
        solicitud.fecha_resolucion = None
    solicitud.save()
    Movimiento.objects.create(
        solicitud=solicitud, tipo=Movimiento.Tipo.CAMBIO_ESTADO, estado_anterior=anterior,
        estado_nuevo=destino, usuario=usuario, motivo=motivo,
    )
    bus.notificar(Evento(TipoEvento.ESTADO, solicitud, usuario, detalle=motivo))
    return solicitud


@transaction.atomic
def agregar_observacion(usuario, solicitud, texto):
    """RF08: observaciones del personal. No se permiten sobre solicitudes cerradas/rechazadas."""
    if usuario.rol == Rol.ESTUDIANTE or (
        usuario.rol == Rol.FUNCIONARIO and solicitud.responsable_id != usuario.id
    ):
        raise ReglaNegocioError("No tienes autorización para registrar observaciones en esta solicitud.")
    if not solicitud.es_modificable:
        raise ReglaNegocioError("Una solicitud cerrada o rechazada no puede modificarse.")
    texto = _exigir_texto(texto, "La observación no puede estar vacía.")
    observacion = Observacion.objects.create(solicitud=solicitud, autor=usuario, texto=texto)
    bus.notificar(Evento(TipoEvento.OBSERVACION, solicitud, usuario, detalle=texto))
    return observacion


# --- Consultas con control de acceso ------------------------------------------------------
def solicitudes_visibles(usuario):
    """RN-09: el estudiante solo ve las suyas; el funcionario las asignadas; gestores todas."""
    base = Solicitud.objects.select_related("solicitante", "categoria", "responsable")
    if usuario.rol == Rol.ESTUDIANTE:
        return base.filter(solicitante=usuario)
    if usuario.rol == Rol.FUNCIONARIO:
        return base.filter(responsable=usuario)
    return base


def funcionarios_activos():
    return Usuario.objects.filter(rol=Rol.FUNCIONARIO, is_active=True)
