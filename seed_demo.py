"""Carga datos de demostración: usuarios de los 4 roles, categorías y solicitudes en todos los estados.

Uso:  python manage.py seed_demo [--reset]
"""
import random
from datetime import timedelta

from django.core.management.base import BaseCommand
from django.db import transaction
from django.utils import timezone

from accounts.models import Rol, Usuario
from solicitudes import servicios
from solicitudes.models import Categoria, Estado, Movimiento, Notificacion, Observacion, Solicitud

CLAVE = "Atiende2026*"

CATEGORIAS = [
    ("Certificados y constancias", "Certificados de estudio, notas y constancias", 24),
    ("Soporte técnico", "Plataformas, correo institucional y redes", 12),
    ("Bienestar universitario", "Becas, apoyo psicológico, deportes", 72),
    ("Registro y control académico", "Matrículas, homologaciones y cambios de grupo", 48),
    ("Biblioteca", "Préstamos, recursos digitales y multas", 24),
    ("Financiera y tesorería", "Pagos, recibos y paz y salvo", 48),
]

USUARIOS = [
    ("admin", "Laura", "Mendoza", Rol.ADMINISTRADOR, "TI"),
    ("supervisor", "Carlos", "Rojas", Rol.SUPERVISOR, "Dirección de Servicios"),
    ("funcionario1", "María", "Pérez", Rol.FUNCIONARIO, "Registro y control"),
    ("funcionario2", "Jorge", "Castillo", Rol.FUNCIONARIO, "Soporte técnico"),
    ("funcionario3", "Ana", "Vargas", Rol.FUNCIONARIO, "Bienestar universitario"),
    ("estudiante1", "Andrés", "Ospino", Rol.ESTUDIANTE, "Ingeniería de Sistemas"),
    ("estudiante2", "Julián", "Balaguera", Rol.ESTUDIANTE, "Ingeniería de Sistemas"),
    ("estudiante3", "Daniel", "Benítez", Rol.ESTUDIANTE, "Ingeniería de Sistemas"),
    ("estudiante4", "Sofía", "Herrera", Rol.ESTUDIANTE, "Administración"),
]

ASUNTOS = [
    ("Certificado de notas del semestre", 0), ("No puedo ingresar al aula virtual", 1),
    ("Solicitud de beca de alimentación", 2), ("Homologación de materias", 3),
    ("Préstamo de libro agotado", 4), ("Recibo de matrícula con error", 5),
    ("Constancia de estudio para EPS", 0), ("Correo institucional bloqueado", 1),
    ("Cita con psicología", 2), ("Cambio de grupo en Cálculo II", 3),
    ("Acceso a base de datos científica", 4), ("Paz y salvo financiero", 5),
    ("Certificado de buena conducta", 0), ("Wi-Fi inestable en el bloque B", 1),
    ("Apoyo para transporte", 2), ("Cancelación de materia", 3),
    ("Multa de biblioteca injusta", 4), ("Descuento por pronto pago", 5),
    ("Constancia de egresado", 0), ("Reinicio de contraseña del portal", 1),
]


class Command(BaseCommand):
    help = "Crea datos de demostración para Atiende+."

    def add_arguments(self, parser):
        parser.add_argument("--reset", action="store_true", help="Borra solicitudes y notificaciones antes.")

    @transaction.atomic
    def handle(self, *args, **opts):
        random.seed(2026)
        if opts["reset"]:
            for modelo in (Notificacion, Observacion, Movimiento, Solicitud):
                modelo.objects.all().delete()

        usuarios = {}
        for i, (username, nombre, apellido, rol, dep) in enumerate(USUARIOS, start=1):
            u, creado = Usuario.objects.get_or_create(username=username, defaults={
                "first_name": nombre, "last_name": apellido, "rol": rol, "dependencia": dep,
                "email": f"{username}@universidad.edu.co",
                "codigo": f"2026{i:04d}" if rol == Rol.ESTUDIANTE else None,
                "is_staff": rol == Rol.ADMINISTRADOR, "is_superuser": rol == Rol.ADMINISTRADOR,
            })
            if creado:
                u.set_password(CLAVE)
                u.save()
            usuarios[username] = u

        cats = [Categoria.objects.get_or_create(
            nombre=n, defaults={"descripcion": d, "sla_horas": h})[0] for n, d, h in CATEGORIAS]

        if Solicitud.objects.exists():
            self.stdout.write(self.style.WARNING("Ya existen solicitudes; usa --reset para recrearlas."))
            return

        estudiantes = [u for k, u in usuarios.items() if k.startswith("estudiante")]
        funcionarios = [u for k, u in usuarios.items() if k.startswith("funcionario")]
        admin, sup = usuarios["admin"], usuarios["supervisor"]
        # Estado objetivo para cada solicitud de demostración.
        objetivos = ["REGISTRADA"] * 3 + ["ASIGNADA"] * 3 + ["EN_PROCESO"] * 4 + ["RESUELTA"] * 3 + \
                    ["CERRADA"] * 5 + ["RECHAZADA"] * 1 + ["REABIERTA"] * 1
        ahora = timezone.now()
        for (asunto, ci), objetivo in zip(ASUNTOS, objetivos):
            est = random.choice(estudiantes)
            s = servicios.registrar_solicitud(
                est, categoria=cats[ci], titulo=asunto, prioridad=random.choice(
                    ["BAJA", "MEDIA", "MEDIA", "ALTA", "URGENTE"]),
                descripcion=f"{asunto}. Solicito amablemente su atención a este caso "
                            f"lo antes posible. Gracias.")
            self._avanzar(s, objetivo, sup, admin, random.choice(funcionarios), est)
            # Distribuye las fechas en las últimas semanas para que los reportes sean ilustrativos.
            atras = timedelta(days=random.randint(1, 40), hours=random.randint(0, 12))
            Solicitud.objects.filter(pk=s.pk).update(
                fecha_registro=ahora - atras, fecha_limite=None)
            s.refresh_from_db()
            s.fecha_limite = s.calcular_fecha_limite()
            if s.fecha_resolucion:
                s.fecha_resolucion = s.fecha_registro + timedelta(
                    hours=random.uniform(2, s.categoria.sla_horas * 1.4))
            if s.fecha_cierre:
                s.fecha_cierre = (s.fecha_resolucion or s.fecha_registro) + timedelta(hours=3)
            s.save()
            # Alinea el historial y las observaciones con la fecha de registro simulada.
            for i, m in enumerate(s.movimientos.order_by("id")):
                Movimiento.objects.filter(pk=m.pk).update(fecha=s.fecha_registro + timedelta(hours=i * 2))
            for i, o in enumerate(s.observaciones.order_by("id")):
                Observacion.objects.filter(pk=o.pk).update(fecha=s.fecha_registro + timedelta(hours=3 + i))
            s.notificaciones.update(fecha=s.fecha_registro + timedelta(hours=1))
        self.stdout.write(self.style.SUCCESS(
            f"Datos de demostración listos. Contraseña de todos los usuarios: {CLAVE}"))

    def _avanzar(self, s, objetivo, sup, admin, func, est):
        if objetivo == "REGISTRADA":
            return
        if objetivo == "RECHAZADA":
            servicios.cambiar_estado(sup, s, Estado.RECHAZADA,
                                     motivo="La solicitud no corresponde a un servicio de la universidad.")
            return
        servicios.asignar_responsable(sup, s, func, "Asignación inicial según la categoría.")
        if objetivo == "ASIGNADA":
            return
        servicios.cambiar_estado(func, s, Estado.EN_PROCESO, motivo="Inicio la atención del caso.")
        servicios.agregar_observacion(func, s, "Se contactó al solicitante para validar los datos.")
        if objetivo == "EN_PROCESO":
            return
        servicios.cambiar_estado(func, s, Estado.RESUELTA,
                                 solucion="Se atendió la solicitud y se notificó al solicitante por el portal.")
        if objetivo == "RESUELTA":
            return
        servicios.cambiar_estado(est, s, Estado.CERRADA, motivo="Conforme con la solución recibida.")
        if objetivo == "REABIERTA":
            servicios.cambiar_estado(sup, s, Estado.REABIERTA, motivo="El solicitante reporta que el problema persiste.")
