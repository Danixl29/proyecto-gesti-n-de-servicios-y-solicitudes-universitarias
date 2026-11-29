"""Pruebas del patrón State, del patrón Observer, del SLA y de los modelos."""
from datetime import timedelta
from unittest import mock

from django.core import mail
from django.test import override_settings
from django.utils import timezone

from accounts.models import Rol, Usuario
from solicitudes import servicios
from solicitudes.eventos import (Evento, NotificadorCorreo, Observador, Sujeto, TipoEvento,
                                 destinatarios_de, mensaje_de)
from solicitudes.models import Categoria, Estado, Notificacion, Solicitud
from solicitudes.states import (EstadoCerrada, EstadoRechazada, EstadoRegistrada, estado_de)

from .base import BaseTest


class EstadosTests(BaseTest):
    def test_fabrica_devuelve_estado_correcto(self):
        self.assertIsInstance(estado_de(Estado.REGISTRADA), EstadoRegistrada)
        self.assertIsInstance(estado_de(self.nueva()), EstadoRegistrada)

    def test_cada_estado_tiene_su_clase(self):
        for codigo, _ in Estado.choices:
            self.assertEqual(estado_de(codigo).codigo, codigo)

    def test_cerrada_y_rechazada_no_son_modificables(self):
        self.assertFalse(EstadoCerrada().modificable)
        self.assertFalse(EstadoRechazada().modificable)
        self.assertEqual(EstadoRechazada().destinos(), [])

    def test_ciclo_principal_es_el_del_enunciado(self):
        self.assertIn(Estado.ASIGNADA, estado_de("REGISTRADA").destinos())
        self.assertIn(Estado.EN_PROCESO, estado_de("ASIGNADA").destinos())
        self.assertIn(Estado.RESUELTA, estado_de("EN_PROCESO").destinos())
        self.assertIn(Estado.CERRADA, estado_de("RESUELTA").destinos())

    def test_destinos_para_depende_del_rol(self):
        s = self.resuelta()
        self.assertEqual(set(estado_de(s).destinos_para(self.est, s)), {Estado.CERRADA, Estado.REABIERTA})
        self.assertEqual(estado_de(s).destinos_para(self.func2, s), [])


class ObserverTests(BaseTest):
    def test_registro_notifica_a_gestores_no_al_actor(self):
        s = self.nueva()
        destinatarios = {n.destinatario for n in s.notificaciones.all()}
        self.assertEqual(destinatarios, {self.sup, self.admin})
        self.assertNotIn(self.est, destinatarios)

    def test_asignacion_notifica_a_responsable_y_solicitante(self):
        s = self.nueva()
        s.notificaciones.all().delete()
        servicios.asignar_responsable(self.sup, s, self.func)
        self.assertEqual({n.destinatario for n in s.notificaciones.all()}, {self.est, self.func})

    def test_cambio_de_estado_notifica_a_la_contraparte(self):
        s = self.asignada()
        s.notificaciones.all().delete()
        servicios.cambiar_estado(self.func, s, "EN_PROCESO", motivo="Inicio")
        self.assertEqual({n.destinatario for n in s.notificaciones.all()}, {self.est})

    def test_observacion_notifica_al_solicitante(self):
        s = self.asignada()
        s.notificaciones.all().delete()
        servicios.agregar_observacion(self.func, s, "Novedad")
        self.assertTrue(Notificacion.objects.filter(destinatario=self.est, solicitud=s).exists())

    def test_mensajes_legibles(self):
        s = self.asignada()
        self.assertIn(s.codigo, mensaje_de(Evento(TipoEvento.REGISTRADA, s, self.est)))
        self.assertIn("Func", mensaje_de(Evento(TipoEvento.ASIGNADA, s, self.sup)))
        self.assertIn("Asignada", mensaje_de(Evento(TipoEvento.ESTADO, s, self.sup)))

    def test_sujeto_notifica_a_todos_y_permite_desuscribir(self):
        llamadas = []

        class Espia(Observador):
            def actualizar(self, evento):
                llamadas.append(evento)

        sujeto, espia = Sujeto(), Espia()
        sujeto.suscribir(espia)
        sujeto.suscribir(Espia())  # duplicado por tipo: se ignora
        sujeto.notificar("evento")
        self.assertEqual(llamadas, ["evento"])
        sujeto.desuscribir(espia)
        sujeto.notificar("otro")
        self.assertEqual(len(llamadas), 1)

    def test_correo_desactivado_por_defecto(self):
        self.nueva()
        self.assertEqual(len(mail.outbox), 0)

    @override_settings(NOTIFICAR_POR_CORREO=True,
                       EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend")
    def test_correo_opcional_activable(self):
        s = self.nueva()
        self.assertGreaterEqual(len(mail.outbox), 2)
        self.assertIn(s.codigo, mail.outbox[0].subject)

    def test_destinatarios_excluyen_al_actor(self):
        s = self.asignada()
        self.assertNotIn(self.func, destinatarios_de(Evento(TipoEvento.ESTADO, s, self.func)))

    def test_servicio_publica_evento_en_el_bus(self):
        with mock.patch("solicitudes.servicios.bus") as bus:
            self.nueva()
        self.assertEqual(bus.notificar.call_args[0][0].tipo, TipoEvento.REGISTRADA)


class SlaTests(BaseTest):
    def test_fecha_limite_depende_de_prioridad(self):
        urgente = self.nueva(prioridad="URGENTE")   # 24h * 0.25 = 6h
        baja = self.nueva(prioridad="BAJA")         # 24h * 1.5 = 36h
        self.assertAlmostEqual((urgente.fecha_limite - urgente.fecha_registro).total_seconds() / 3600, 6)
        self.assertAlmostEqual((baja.fecha_limite - baja.fecha_registro).total_seconds() / 3600, 36)

    def test_en_tiempo_por_vencer_y_vencida(self):
        s = self.nueva()
        self.assertEqual(s.estado_sla, "EN_TIEMPO")
        s.fecha_registro = timezone.now() - timedelta(hours=23)
        s.fecha_limite = timezone.now() + timedelta(hours=1)
        self.assertEqual(s.estado_sla, "POR_VENCER")
        s.fecha_limite = timezone.now() - timedelta(minutes=1)
        self.assertEqual(s.estado_sla, "VENCIDA")

    def test_cumplida_e_incumplida(self):
        s = self.resuelta()
        self.assertEqual(s.estado_sla, "CUMPLIDA")
        s.fecha_limite = s.fecha_resolucion - timedelta(hours=1)
        self.assertEqual(s.estado_sla, "INCUMPLIDA")
        self.assertEqual(s.etiqueta_sla, "SLA incumplido")

    def test_rechazada_no_aplica_sla(self):
        s = self.nueva()
        servicios.cambiar_estado(self.sup, s, "RECHAZADA", motivo="No aplica")
        self.assertEqual(s.estado_sla, "NA")

    def test_horas_resolucion(self):
        self.assertIsNone(self.nueva().horas_resolucion)
        self.assertGreaterEqual(self.resuelta().horas_resolucion, 0)


class ModelosTests(BaseTest):
    def test_str_de_modelos(self):
        s = self.asignada()
        self.assertIn(s.codigo, str(s))
        self.assertIn("→", str(s.movimientos.last()))
        self.assertEqual(str(self.cat), "Soporte")
        self.assertIn("Estudiante", str(self.est))
        o = servicios.agregar_observacion(self.func, s, "hola")
        self.assertIn(s.codigo, str(o))
        self.assertIn("Est", str(Notificacion.objects.filter(destinatario=self.est).first()))

    def test_codigo_unico_incremental(self):
        a, b = self.nueva(), self.nueva()
        self.assertNotEqual(a.codigo, b.codigo)

    def test_superusuario_siempre_administrador(self):
        u = Usuario.objects.create_superuser("root", "r@x.co", "Clave-Segura-123")
        self.assertEqual(u.rol, Rol.ADMINISTRADOR)

    def test_codigo_vacio_se_guarda_como_null(self):
        u = Usuario.objects.create(username="sin_codigo", codigo="")
        self.assertIsNone(u.codigo)

    def test_contrasena_se_guarda_con_hash(self):
        self.assertTrue(self.est.password.startswith("pbkdf2_"))
        self.assertNotIn("Clave-Segura-123", self.est.password)

    def test_propiedades_de_rol(self):
        self.assertTrue(self.admin.es_admin and self.admin.es_gestor)
        self.assertTrue(self.sup.es_supervisor and self.sup.es_gestor)
        self.assertTrue(self.func.es_funcionario and not self.func.es_gestor)
        self.assertTrue(self.est.es_estudiante)

    def test_es_modificable_y_abierta(self):
        s = self.cerrada()
        self.assertFalse(s.es_modificable)
        self.assertFalse(s.esta_abierta)
        self.assertTrue(self.nueva().esta_abierta)
