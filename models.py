from datetime import timedelta

from django.conf import settings
from django.db import models
from django.utils import timezone


class Prioridad(models.TextChoices):
    BAJA = "BAJA", "Baja"
    MEDIA = "MEDIA", "Media"
    ALTA = "ALTA", "Alta"
    URGENTE = "URGENTE", "Urgente"


class Canal(models.TextChoices):
    WEB = "WEB", "Portal web"
    CORREO = "CORREO", "Correo electrónico"
    MENSAJERIA = "MENSAJERIA", "Mensajería instantánea"
    PRESENCIAL = "PRESENCIAL", "Atención presencial"


class Estado(models.TextChoices):
    REGISTRADA = "REGISTRADA", "Registrada"
    ASIGNADA = "ASIGNADA", "Asignada"
    EN_PROCESO = "EN_PROCESO", "En proceso"
    RESUELTA = "RESUELTA", "Resuelta"
    CERRADA = "CERRADA", "Cerrada"
    RECHAZADA = "RECHAZADA", "Rechazada"
    REABIERTA = "REABIERTA", "Reabierta"


# Factor que se aplica al tiempo de respuesta (SLA) de la categoría según la prioridad.
FACTOR_SLA = {
    Prioridad.URGENTE: 0.25,
    Prioridad.ALTA: 0.5,
    Prioridad.MEDIA: 1.0,
    Prioridad.BAJA: 1.5,
}


class Categoria(models.Model):
    nombre = models.CharField(max_length=80, unique=True)
    descripcion = models.CharField(max_length=255, blank=True)
    sla_horas = models.PositiveIntegerField(
        "tiempo de respuesta (horas)", default=48,
        help_text="Tiempo máximo de resolución para prioridad media.",
    )
    activa = models.BooleanField(default=True)

    class Meta:
        ordering = ["nombre"]

    def __str__(self):
        return self.nombre


class Solicitud(models.Model):
    codigo = models.CharField(max_length=20, unique=True, null=True, blank=True, editable=False)
    fecha_registro = models.DateTimeField(default=timezone.now, editable=False)
    solicitante = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="solicitudes_registradas"
    )
    categoria = models.ForeignKey(Categoria, on_delete=models.PROTECT, related_name="solicitudes")
    titulo = models.CharField(max_length=120)
    descripcion = models.TextField()
    prioridad = models.CharField(max_length=10, choices=Prioridad.choices, default=Prioridad.MEDIA)
    canal = models.CharField(max_length=12, choices=Canal.choices, default=Canal.WEB)
    responsable = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True,
        related_name="solicitudes_asignadas",
    )
    estado = models.CharField(max_length=12, choices=Estado.choices, default=Estado.REGISTRADA)
    solucion = models.TextField("solución / observación final", blank=True)
    fecha_limite = models.DateTimeField(null=True, blank=True)
    fecha_resolucion = models.DateTimeField(null=True, blank=True)
    fecha_cierre = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-fecha_registro"]
        verbose_name_plural = "solicitudes"
        indexes = [
            models.Index(fields=["estado"]),
            models.Index(fields=["fecha_registro"]),
        ]

    def save(self, *args, **kwargs):
        if not self.fecha_limite:
            self.fecha_limite = self.calcular_fecha_limite()
        super().save(*args, **kwargs)
        if not self.codigo:
            self.codigo = f"SOL-{self.fecha_registro.year}-{self.pk:05d}"
            super().save(update_fields=["codigo"])

    def calcular_fecha_limite(self):
        horas = self.categoria.sla_horas * FACTOR_SLA[self.prioridad]
        return self.fecha_registro + timedelta(hours=horas)

    # --- Consultas de estado -------------------------------------------------
    @property
    def esta_abierta(self):
        return self.estado not in (Estado.CERRADA, Estado.RECHAZADA, Estado.RESUELTA)

    @property
    def es_modificable(self):
        """Una solicitud Cerrada o Rechazada no puede modificarse (salvo reapertura)."""
        return self.estado not in (Estado.CERRADA, Estado.RECHAZADA)

    @property
    def estado_sla(self):
        """Semáforo de SLA: CUMPLIDA, INCUMPLIDA, EN_TIEMPO, POR_VENCER o VENCIDA."""
        if self.estado == Estado.RECHAZADA:
            return "NA"
        if self.fecha_resolucion:
            return "CUMPLIDA" if self.fecha_resolucion <= self.fecha_limite else "INCUMPLIDA"
        ahora = timezone.now()
        if ahora > self.fecha_limite:
            return "VENCIDA"
        total = (self.fecha_limite - self.fecha_registro).total_seconds()
        restante = (self.fecha_limite - ahora).total_seconds()
        return "POR_VENCER" if total and restante / total < 0.25 else "EN_TIEMPO"

    @property
    def etiqueta_sla(self):
        return {
            "CUMPLIDA": "SLA cumplido", "INCUMPLIDA": "SLA incumplido", "EN_TIEMPO": "En tiempo",
            "POR_VENCER": "Por vencer", "VENCIDA": "SLA vencido", "NA": "No aplica",
        }[self.estado_sla]

    @property
    def horas_resolucion(self):
        if not self.fecha_resolucion:
            return None
        return (self.fecha_resolucion - self.fecha_registro).total_seconds() / 3600

    def __str__(self):
        return f"{self.codigo} - {self.titulo}"


class Movimiento(models.Model):
    """Historial inmutable: cada cambio de estado, asignación o reapertura queda registrado."""

    class Tipo(models.TextChoices):
        REGISTRO = "REGISTRO", "Registro"
        CAMBIO_ESTADO = "ESTADO", "Cambio de estado"
        ASIGNACION = "ASIGNACION", "Asignación"

    solicitud = models.ForeignKey(Solicitud, on_delete=models.CASCADE, related_name="movimientos")
    tipo = models.CharField(max_length=12, choices=Tipo.choices)
    estado_anterior = models.CharField(max_length=12, choices=Estado.choices, blank=True)
    estado_nuevo = models.CharField(max_length=12, choices=Estado.choices)
    usuario = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    fecha = models.DateTimeField(default=timezone.now)
    motivo = models.TextField()

    class Meta:
        ordering = ["fecha", "id"]

    def __str__(self):
        return f"{self.solicitud.codigo}: {self.estado_anterior or '-'} → {self.estado_nuevo}"


class Observacion(models.Model):
    solicitud = models.ForeignKey(Solicitud, on_delete=models.CASCADE, related_name="observaciones")
    autor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    texto = models.TextField()
    fecha = models.DateTimeField(default=timezone.now)

    class Meta:
        ordering = ["fecha", "id"]

    def __str__(self):
        return f"Observación de {self.autor} en {self.solicitud.codigo}"


class Notificacion(models.Model):
    destinatario = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="notificaciones"
    )
    solicitud = models.ForeignKey(Solicitud, on_delete=models.CASCADE, related_name="notificaciones")
    mensaje = models.CharField(max_length=255)
    fecha = models.DateTimeField(default=timezone.now)
    leida = models.BooleanField(default=False)

    class Meta:
        ordering = ["-fecha", "-id"]
        verbose_name_plural = "notificaciones"

    def __str__(self):
        return f"{self.destinatario}: {self.mensaje}"
