"""Pruebas de las reglas de negocio (RN-01 … RN-09) sobre la capa de servicios."""
from django.contrib.auth.models import AnonymousUser

from solicitudes import servicios
from solicitudes.models import Categoria, Estado, Movimiento, Solicitud
from solicitudes.servicios import ReglaNegocioError

from .base import BaseTest


class RegistroTests(BaseTest):
    def test_rn03_estado_inicial_registrada_y_codigo(self):
        s = self.nueva()
        self.assertEqual(s.estado, Estado.REGISTRADA)
        self.assertRegex(s.codigo, r"^SOL-\d{4}-\d{5}$")
        self.assertEqual(s.solicitante, self.est)

    def test_registro_crea_movimiento_inicial(self):
        s = self.nueva()
        m = s.movimientos.get()
        self.assertEqual((m.tipo, m.estado_nuevo, m.usuario), ("REGISTRO", Estado.REGISTRADA, self.est))

    def test_rn01_usuario_anonimo_no_puede_registrar(self):
        with self.assertRaises(ReglaNegocioError):
            servicios.registrar_solicitud(AnonymousUser(), categoria=self.cat, titulo="x",
                                          descripcion="descripcion larga", prioridad="MEDIA")

    def test_rn01_usuario_inactivo_no_puede_registrar(self):
        self.est.is_active = False
        with self.assertRaises(ReglaNegocioError):
            self.nueva()

    def test_rn02_categoria_obligatoria(self):
        with self.assertRaises(ReglaNegocioError):
            self.nueva(categoria=None)

    def test_categoria_inactiva_rechazada(self):
        inactiva = Categoria.objects.create(nombre="Vieja", activa=False)
        with self.assertRaises(ReglaNegocioError):
            self.nueva(categoria=inactiva)

    def test_descripcion_muy_corta_rechazada(self):
        with self.assertRaises(ReglaNegocioError):
            self.nueva(descripcion="corta")

    def test_titulo_vacio_rechazado(self):
        with self.assertRaises(ReglaNegocioError):
            self.nueva(titulo="   ")

    def test_funcionario_no_puede_registrar(self):
        with self.assertRaises(ReglaNegocioError):
            self.nueva(solicitante=self.func)

    def test_gestor_registra_en_nombre_de_estudiante(self):
        s = servicios.registrar_solicitud(
            self.sup, categoria=self.cat, titulo="Atención presencial",
            descripcion="El estudiante llegó a ventanilla.", prioridad="ALTA",
            canal="PRESENCIAL", solicitante=self.est2)
        self.assertEqual(s.solicitante, self.est2)
        self.assertEqual(s.canal, "PRESENCIAL")

    def test_gestor_sin_solicitante_falla(self):
        with self.assertRaises(ReglaNegocioError):
            servicios.registrar_solicitud(self.sup, categoria=self.cat, titulo="x",
                                          descripcion="descripcion larga", prioridad="MEDIA")

    def test_estudiante_no_puede_suplantar_solicitante(self):
        s = servicios.registrar_solicitud(
            self.est, categoria=self.cat, titulo="Mía", descripcion="descripcion larga ok",
            prioridad="MEDIA", solicitante=self.est2)
        self.assertEqual(s.solicitante, self.est)


class AsignacionTests(BaseTest):
    def test_rn05_gestor_asigna_y_pasa_a_asignada(self):
        s = self.nueva()
        servicios.asignar_responsable(self.sup, s, self.func)
        s.refresh_from_db()
        self.assertEqual((s.estado, s.responsable), (Estado.ASIGNADA, self.func))

    def test_rn05_admin_tambien_puede_asignar(self):
        s = self.nueva()
        servicios.asignar_responsable(self.admin, s, self.func)
        self.assertEqual(s.responsable, self.func)

    def test_rn05_estudiante_no_puede_asignar(self):
        with self.assertRaises(ReglaNegocioError):
            servicios.asignar_responsable(self.est, self.nueva(), self.func)

    def test_rn05_funcionario_no_puede_asignar(self):
        with self.assertRaises(ReglaNegocioError):
            servicios.asignar_responsable(self.func, self.nueva(), self.func)

    def test_responsable_debe_ser_funcionario(self):
        with self.assertRaises(ReglaNegocioError):
            servicios.asignar_responsable(self.sup, self.nueva(), self.est)

    def test_reasignacion_registra_movimiento(self):
        s = self.asignada()
        servicios.asignar_responsable(self.sup, s, self.func2, "Carga de trabajo")
        s.refresh_from_db()
        self.assertEqual(s.responsable, self.func2)
        ultimo = s.movimientos.last()
        self.assertIn("Reasignada", ultimo.motivo)
        self.assertIn("Carga de trabajo", ultimo.motivo)

    def test_no_se_asigna_solicitud_cerrada(self):
        with self.assertRaises(ReglaNegocioError):
            servicios.asignar_responsable(self.sup, self.cerrada(), self.func2)


class CicloDeVidaTests(BaseTest):
    def test_flujo_completo_hasta_cerrada(self):
        s = self.cerrada()
        self.assertEqual(s.estado, Estado.CERRADA)
        self.assertIsNotNone(s.fecha_resolucion)
        self.assertIsNotNone(s.fecha_cierre)
        self.assertEqual([m.estado_nuevo for m in s.movimientos.all()],
                         ["REGISTRADA", "ASIGNADA", "EN_PROCESO", "RESUELTA", "CERRADA"])

    def test_rn08_cada_cambio_guarda_fecha_usuario_y_motivo(self):
        s = self.en_proceso()
        for m in s.movimientos.all():
            self.assertTrue(m.fecha and m.usuario and m.motivo.strip())

    def test_rn06_resuelta_exige_solucion(self):
        s = self.en_proceso()
        with self.assertRaises(ReglaNegocioError):
            servicios.cambiar_estado(self.func, s, "RESUELTA", motivo="listo")
        with self.assertRaises(ReglaNegocioError):
            servicios.cambiar_estado(self.func, s, "RESUELTA", solucion="corta")
        s.refresh_from_db()
        self.assertEqual(s.estado, Estado.EN_PROCESO)

    def test_resuelta_guarda_solucion(self):
        s = self.resuelta()
        self.assertIn("restableció", s.solucion)

    def test_transicion_invalida_registrada_a_resuelta(self):
        s = self.nueva()
        with self.assertRaises(ReglaNegocioError):
            servicios.cambiar_estado(self.sup, s, "RESUELTA", solucion="Solución larga válida")

    def test_no_se_puede_saltar_en_proceso(self):
        s = self.asignada()
        with self.assertRaises(ReglaNegocioError):
            servicios.cambiar_estado(self.func, s, "RESUELTA", solucion="Solución larga válida")

    def test_estado_ASIGNADA_solo_por_accion_asignar(self):
        with self.assertRaises(ReglaNegocioError):
            servicios.cambiar_estado(self.sup, self.nueva(), "ASIGNADA", motivo="x")

    def test_motivo_obligatorio_en_cambios(self):
        s = self.asignada()
        with self.assertRaises(ReglaNegocioError):
            servicios.cambiar_estado(self.func, s, "EN_PROCESO", motivo="  ")

    def test_funcionario_ajeno_no_puede_cambiar_estado(self):
        s = self.asignada()
        with self.assertRaises(ReglaNegocioError):
            servicios.cambiar_estado(self.func2, s, "EN_PROCESO", motivo="intento")

    def test_estudiante_no_puede_poner_en_proceso(self):
        s = self.asignada()
        with self.assertRaises(ReglaNegocioError):
            servicios.cambiar_estado(self.est, s, "EN_PROCESO", motivo="intento")

    def test_estudiante_ajeno_no_puede_cerrar(self):
        s = self.resuelta()
        with self.assertRaises(ReglaNegocioError):
            servicios.cambiar_estado(self.est2, s, "CERRADA", motivo="intento")

    def test_rechazar_requiere_gestor_y_motivo(self):
        s = self.nueva()
        with self.assertRaises(ReglaNegocioError):
            servicios.cambiar_estado(self.func, s, "RECHAZADA", motivo="no")
        with self.assertRaises(ReglaNegocioError):
            servicios.cambiar_estado(self.sup, s, "RECHAZADA", motivo="")
        servicios.cambiar_estado(self.sup, s, "RECHAZADA", motivo="Fuera de alcance")
        self.assertEqual(s.estado, Estado.RECHAZADA)

    def test_rn07_cerrada_no_se_modifica(self):
        s = self.cerrada()
        with self.assertRaises(ReglaNegocioError):
            servicios.cambiar_estado(self.sup, s, "EN_PROCESO", motivo="forzar")
        with self.assertRaises(ReglaNegocioError):
            servicios.agregar_observacion(self.sup, s, "comentario")

    def test_rechazada_es_estado_final(self):
        s = self.nueva()
        servicios.cambiar_estado(self.sup, s, "RECHAZADA", motivo="Fuera de alcance")
        with self.assertRaises(ReglaNegocioError):
            servicios.cambiar_estado(self.sup, s, "REABIERTA", motivo="otra vez")

    def test_rn07_reapertura_autorizada_de_cerrada(self):
        s = self.cerrada()
        with self.assertRaises(ReglaNegocioError):
            servicios.cambiar_estado(self.est, s, "REABIERTA", motivo="no autorizado")
        servicios.cambiar_estado(self.sup, s, "REABIERTA", motivo="Persiste el problema")
        s.refresh_from_db()
        self.assertEqual(s.estado, Estado.REABIERTA)
        self.assertIsNone(s.fecha_cierre)

    def test_estudiante_puede_reabrir_resuelta_propia(self):
        s = self.resuelta()
        servicios.cambiar_estado(self.est, s, "REABIERTA", motivo="No quedó resuelto")
        self.assertEqual(s.estado, Estado.REABIERTA)

    def test_reabierta_se_puede_reasignar_y_reprocesar(self):
        s = self.cerrada()
        servicios.cambiar_estado(self.sup, s, "REABIERTA", motivo="Persiste")
        servicios.asignar_responsable(self.sup, s, self.func2)
        servicios.cambiar_estado(self.func2, s, "EN_PROCESO", motivo="Retomo el caso")
        self.assertEqual(s.estado, Estado.EN_PROCESO)
        self.assertEqual(s.movimientos.count(), 8)

    def test_historial_conserva_todas_las_transiciones(self):
        s = self.cerrada()
        self.assertEqual(Movimiento.objects.filter(solicitud=s).count(), 5)


class ObservacionTests(BaseTest):
    def test_responsable_registra_observacion(self):
        o = servicios.agregar_observacion(self.func, self.asignada(), "  Llamé al solicitante ")
        self.assertEqual(o.texto, "Llamé al solicitante")

    def test_estudiante_no_registra_observaciones(self):
        with self.assertRaises(ReglaNegocioError):
            servicios.agregar_observacion(self.est, self.asignada(), "hola")

    def test_funcionario_ajeno_no_observa(self):
        with self.assertRaises(ReglaNegocioError):
            servicios.agregar_observacion(self.func2, self.asignada(), "hola")

    def test_observacion_vacia_rechazada(self):
        with self.assertRaises(ReglaNegocioError):
            servicios.agregar_observacion(self.func, self.asignada(), "   ")


class VisibilidadTests(BaseTest):
    def test_rn09_estudiante_solo_ve_las_suyas(self):
        mia, ajena = self.nueva(), self.nueva(solicitante=self.est2)
        visibles = servicios.solicitudes_visibles(self.est)
        self.assertIn(mia, visibles)
        self.assertNotIn(ajena, visibles)

    def test_funcionario_solo_ve_asignadas(self):
        a, b = self.asignada(), self.nueva()
        visibles = servicios.solicitudes_visibles(self.func)
        self.assertIn(a, visibles)
        self.assertNotIn(b, visibles)

    def test_gestores_ven_todas(self):
        self.nueva(), self.nueva(solicitante=self.est2)
        self.assertEqual(servicios.solicitudes_visibles(self.sup).count(), Solicitud.objects.count())
        self.assertEqual(servicios.solicitudes_visibles(self.admin).count(), Solicitud.objects.count())
