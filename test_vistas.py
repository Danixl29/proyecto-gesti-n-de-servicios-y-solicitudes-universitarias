"""Pruebas de integración: vistas, control de acceso por rol, usuarios, categorías, reportes."""
import csv
import io
from datetime import date, timedelta

from django.urls import reverse
from django.utils import timezone

from accounts.models import Rol, Usuario
from reportes.consultas import FiltroReporteForm, estadisticas, filtrar
from solicitudes import servicios
from solicitudes.models import Categoria, Estado, Notificacion, Solicitud

from .base import BaseTest


class AutenticacionTests(BaseTest):
    def test_rutas_protegidas_redirigen_al_login(self):
        for nombre in ["dashboard", "solicitud_lista", "solicitud_crear", "notificacion_lista",
                       "reporte", "usuario_lista", "categoria_lista", "perfil"]:
            r = self.client.get(reverse(nombre))
            self.assertEqual(r.status_code, 302, nombre)
            self.assertIn("/login/", r["Location"])

    def test_login_correcto_e_incorrecto(self):
        r = self.client.post(reverse("login"), {"username": "est", "password": "Clave-Segura-123"})
        self.assertRedirects(r, reverse("dashboard"))
        self.client.logout()
        r = self.client.post(reverse("login"), {"username": "est", "password": "mala"})
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "incorrectos")

    def test_usuario_inactivo_no_puede_ingresar(self):
        self.est.is_active = False
        self.est.save()
        r = self.client.post(reverse("login"), {"username": "est", "password": "Clave-Segura-123"})
        self.assertEqual(r.status_code, 200)

    def test_logout_por_post(self):
        c = self.entrar(self.est)
        c.post(reverse("logout"))
        self.assertEqual(c.get(reverse("dashboard")).status_code, 302)

    def test_login_muestra_formulario(self):
        self.assertContains(self.client.get(reverse("login")), "Inicia sesión")


class AccesoPorRolTests(BaseTest):
    def codigo(self, usuario, nombre, *args):
        return self.entrar(usuario).get(reverse(nombre, args=args)).status_code

    def test_matriz_de_permisos(self):
        esperado = {
            "usuario_lista": {"admin": 200, "sup": 403, "func": 403, "est": 403},
            "categoria_lista": {"admin": 200, "sup": 403, "func": 403, "est": 403},
            "reporte": {"admin": 200, "sup": 200, "func": 403, "est": 403},
            "solicitud_crear": {"admin": 200, "sup": 200, "func": 403, "est": 200},
            "solicitud_lista": {"admin": 200, "sup": 200, "func": 200, "est": 200},
            "dashboard": {"admin": 200, "sup": 200, "func": 200, "est": 200},
        }
        for nombre, por_rol in esperado.items():
            for rol, codigo in por_rol.items():
                with self.subTest(vista=nombre, rol=rol):
                    self.assertEqual(self.codigo(getattr(self, rol), nombre), codigo)

    def test_pagina_403_personalizada(self):
        r = self.entrar(self.est).get(reverse("usuario_lista"))
        self.assertContains(r, "Acceso denegado", status_code=403)

    def test_estudiante_no_ve_solicitud_ajena(self):
        ajena = self.nueva(solicitante=self.est2)
        self.assertEqual(self.codigo(self.est, "solicitud_detalle", ajena.pk), 403)

    def test_estudiante_ve_la_suya_y_admin_cualquiera(self):
        s = self.nueva()
        self.assertEqual(self.codigo(self.est, "solicitud_detalle", s.pk), 200)
        self.assertEqual(self.codigo(self.admin, "solicitud_detalle", s.pk), 200)

    def test_funcionario_no_ve_no_asignadas(self):
        self.assertEqual(self.codigo(self.func, "solicitud_detalle", self.nueva().pk), 403)

    def test_estudiante_no_puede_ejecutar_acciones_por_post_en_ajena(self):
        ajena = self.nueva(solicitante=self.est2)
        c = self.entrar(self.est)
        for nombre, datos in [("solicitud_asignar", {"responsable": self.func.pk}),
                              ("solicitud_cambiar_estado", {"destino": "RECHAZADA", "motivo": "x"}),
                              ("solicitud_observar", {"texto": "x"})]:
            self.assertEqual(c.post(reverse(nombre, args=[ajena.pk]), datos).status_code, 403)

    def test_estudiante_no_puede_asignar_su_propia_solicitud(self):
        s = self.nueva()
        self.entrar(self.est).post(reverse("solicitud_asignar", args=[s.pk]), {"responsable": self.func.pk})
        s.refresh_from_db()
        self.assertEqual(s.estado, Estado.REGISTRADA)
        self.assertIsNone(s.responsable)

    def test_metodos_get_no_permitidos_en_acciones(self):
        s = self.nueva()
        self.assertEqual(self.entrar(self.sup).get(reverse("solicitud_asignar", args=[s.pk])).status_code, 405)


class SolicitudVistasTests(BaseTest):
    def test_estudiante_registra_solicitud(self):
        r = self.entrar(self.est).post(reverse("solicitud_crear"), {
            "titulo": "Constancia", "categoria": self.cat.pk, "prioridad": "ALTA",
            "descripcion": "Necesito una constancia de estudio."}, follow=True)
        s = Solicitud.objects.get(titulo="Constancia")
        self.assertRedirects(r, reverse("solicitud_detalle", args=[s.pk]))
        self.assertEqual((s.solicitante, s.estado), (self.est, Estado.REGISTRADA))

    def test_formulario_invalido_no_persiste(self):
        r = self.entrar(self.est).post(reverse("solicitud_crear"), {
            "titulo": "", "categoria": "", "prioridad": "ALTA", "descripcion": "corta"})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(Solicitud.objects.count(), 0)
        self.assertContains(r, "Este campo es obligatorio")

    def test_categoria_inactiva_no_aparece_en_formulario(self):
        Categoria.objects.create(nombre="Obsoleta", activa=False)
        self.assertNotContains(self.entrar(self.est).get(reverse("solicitud_crear")), "Obsoleta")

    def test_gestor_registra_para_estudiante_via_canal(self):
        self.entrar(self.sup).post(reverse("solicitud_crear"), {
            "titulo": "En ventanilla", "categoria": self.cat.pk, "prioridad": "MEDIA",
            "descripcion": "Atención presencial del estudiante.", "canal": "PRESENCIAL",
            "solicitante": self.est2.pk})
        s = Solicitud.objects.get(titulo="En ventanilla")
        self.assertEqual((s.solicitante, s.canal), (self.est2, "PRESENCIAL"))

    def test_lista_filtra_y_busca(self):
        self.nueva(titulo="Alfa unico")
        self.nueva(titulo="Beta", prioridad="URGENTE")
        c = self.entrar(self.sup)
        self.assertContains(c.get(reverse("solicitud_lista"), {"q": "Alfa"}), "Alfa unico")
        self.assertNotContains(c.get(reverse("solicitud_lista"), {"q": "Alfa"}), "Beta")
        self.assertNotContains(c.get(reverse("solicitud_lista"), {"prioridad": "URGENTE"}), "Alfa unico")
        self.assertContains(c.get(reverse("solicitud_lista"), {"estado": "REGISTRADA"}), "Beta")

    def test_lista_paginada(self):
        for i in range(12):
            self.nueva(titulo=f"Caso {i}")
        r = self.entrar(self.sup).get(reverse("solicitud_lista"))
        self.assertEqual(len(r.context["pagina"]), 10)
        self.assertContains(r, "Siguiente")

    def test_estudiante_lista_solo_las_suyas(self):
        self.nueva(titulo="Mia")
        self.nueva(solicitante=self.est2, titulo="DeOtro")
        r = self.entrar(self.est).get(reverse("solicitud_lista"))
        self.assertContains(r, "Mia")
        self.assertNotContains(r, "DeOtro")

    def test_flujo_completo_por_la_interfaz(self):
        s = self.nueva()
        sup = self.entrar(self.sup)
        sup.post(reverse("solicitud_asignar", args=[s.pk]), {"responsable": self.func.pk, "motivo": ""})
        func = self.entrar(self.func)
        func.post(reverse("solicitud_cambiar_estado", args=[s.pk]), {"destino": "EN_PROCESO", "motivo": "Voy"})
        func.post(reverse("solicitud_observar", args=[s.pk]), {"texto": "Revisando logs"})
        func.post(reverse("solicitud_cambiar_estado", args=[s.pk]),
                  {"destino": "RESUELTA", "solucion": "Se restableció el acceso."})
        self.entrar(self.est).post(reverse("solicitud_cambiar_estado", args=[s.pk]),
                                   {"destino": "CERRADA", "motivo": "Todo bien"})
        s.refresh_from_db()
        self.assertEqual(s.estado, Estado.CERRADA)
        detalle = self.entrar(self.est).get(reverse("solicitud_detalle", args=[s.pk]))
        self.assertContains(detalle, "Se restableció el acceso.")
        self.assertContains(detalle, "Historial de movimientos")

    def test_violacion_de_regla_muestra_mensaje_de_error(self):
        s = self.en_proceso()
        r = self.entrar(self.func).post(reverse("solicitud_cambiar_estado", args=[s.pk]),
                                        {"destino": "RESUELTA", "solucion": ""}, follow=True)
        self.assertContains(r, "debes registrar la solución")

    def test_estado_invalido_manipulado_no_rompe(self):
        s = self.asignada()
        r = self.entrar(self.func).post(reverse("solicitud_cambiar_estado", args=[s.pk]),
                                        {"destino": "INVENTADO", "motivo": "x"}, follow=True)
        self.assertContains(r, "Estado inválido")

    def test_asignar_con_datos_invalidos(self):
        s = self.nueva()
        r = self.entrar(self.sup).post(reverse("solicitud_asignar", args=[s.pk]), {"responsable": ""}, follow=True)
        self.assertContains(r, "funcionario válido")

    def test_asignar_a_estudiante_via_post_es_rechazado(self):
        s = self.nueva()
        self.entrar(self.sup).post(reverse("solicitud_asignar", args=[s.pk]), {"responsable": self.est.pk})
        s.refresh_from_db()
        self.assertIsNone(s.responsable)

    def test_detalle_cerrada_muestra_bloqueo_sin_formularios(self):
        s = self.cerrada()
        r = self.entrar(self.func).get(reverse("solicitud_detalle", args=[s.pk]))
        self.assertContains(r, "No admite modificaciones")
        self.assertNotContains(r, "Agregar observación")
        r2 = self.entrar(self.sup).get(reverse("solicitud_detalle", args=[s.pk]))
        self.assertContains(r2, "Reabierta")  # el supervisor sí puede reabrir

    def test_observar_cerrada_por_post_es_rechazado(self):
        s = self.cerrada()
        r = self.entrar(self.sup).post(reverse("solicitud_observar", args=[s.pk]), {"texto": "x"}, follow=True)
        self.assertContains(r, "no puede modificarse")
        self.assertEqual(s.observaciones.count(), 0)

    def test_dashboard_por_rol(self):
        self.nueva()
        self.assertContains(self.entrar(self.sup).get(reverse("dashboard")), "Pendientes de asignar")
        self.assertNotContains(self.entrar(self.est).get(reverse("dashboard")), "Pendientes de asignar")

    def test_dashboard_lista_solicitudes_vencidas(self):
        s = self.nueva()
        Solicitud.objects.filter(pk=s.pk).update(fecha_limite=timezone.now() - timedelta(hours=2))
        self.assertEqual(self.entrar(self.sup).get(reverse("dashboard")).context["n_vencidas"], 1)


class NotificacionVistasTests(BaseTest):
    def test_contador_y_lectura(self):
        s = self.nueva()
        c = self.entrar(self.sup)
        self.assertEqual(c.get(reverse("dashboard")).context["no_leidas"], 1)
        n = Notificacion.objects.filter(destinatario=self.sup).first()
        r = c.post(reverse("notificacion_leer", args=[n.pk]))
        self.assertRedirects(r, reverse("solicitud_detalle", args=[s.pk]))
        n.refresh_from_db()
        self.assertTrue(n.leida)

    def test_no_se_puede_leer_notificacion_ajena(self):
        self.nueva()
        n = Notificacion.objects.filter(destinatario=self.sup).first()
        self.assertEqual(self.entrar(self.est).post(reverse("notificacion_leer", args=[n.pk])).status_code, 404)

    def test_marcar_todas(self):
        self.nueva(), self.nueva()
        c = self.entrar(self.sup)
        c.post(reverse("notificacion_leer_todas"))
        self.assertEqual(self.sup.notificaciones.filter(leida=False).count(), 0)
        self.assertContains(c.get(reverse("notificacion_lista")), "Nueva solicitud")

    def test_contador_anonimo_es_cero(self):
        from solicitudes.context_processors import notificaciones
        from django.test import RequestFactory
        from django.contrib.auth.models import AnonymousUser
        req = RequestFactory().get("/")
        req.user = AnonymousUser()
        self.assertEqual(notificaciones(req), {"no_leidas": 0})


class UsuarioVistasTests(BaseTest):
    datos = {"username": "nuevo", "first_name": "Nuevo", "last_name": "Usuario", "email": "nuevo@uni.edu.co",
             "rol": "FUNCIONARIO", "codigo": "", "telefono": "", "dependencia": "Registro",
             "password1": "Clave-Muy-Segura-9", "password2": "Clave-Muy-Segura-9"}

    def test_admin_crea_usuario_con_hash(self):
        self.entrar(self.admin).post(reverse("usuario_crear"), self.datos)
        u = Usuario.objects.get(username="nuevo")
        self.assertEqual(u.rol, Rol.FUNCIONARIO)
        self.assertTrue(u.check_password("Clave-Muy-Segura-9"))
        self.assertTrue(u.password.startswith("pbkdf2_"))

    def test_contrasena_debil_rechazada(self):
        r = self.entrar(self.admin).post(reverse("usuario_crear"), {**self.datos, "password1": "123", "password2": "123"})
        self.assertFalse(Usuario.objects.filter(username="nuevo").exists())
        self.assertContains(r, "demasiado corta")

    def test_correo_duplicado_rechazado(self):
        r = self.entrar(self.admin).post(reverse("usuario_crear"), {**self.datos, "email": "EST@uni.edu.co"})
        self.assertFalse(Usuario.objects.filter(username="nuevo").exists())
        self.assertContains(r, "Ya existe un usuario con este correo")

    def test_nombre_y_correo_obligatorios(self):
        r = self.entrar(self.admin).post(reverse("usuario_crear"), {**self.datos, "first_name": " ", "email": ""})
        self.assertEqual(Usuario.objects.filter(username="nuevo").count(), 0)
        self.assertEqual(r.status_code, 200)

    def test_admin_cambia_rol(self):
        self.entrar(self.admin).post(reverse("usuario_editar", args=[self.est.pk]), {
            "first_name": "Est", "last_name": "", "email": "est@uni.edu.co", "rol": "SUPERVISOR",
            "codigo": "E001", "telefono": "", "dependencia": "", "is_active": "on"})
        self.est.refresh_from_db()
        self.assertEqual(self.est.rol, Rol.SUPERVISOR)

    def test_admin_no_puede_quitarse_su_rol_ni_desactivarse(self):
        c = self.entrar(self.admin)
        r = c.post(reverse("usuario_editar", args=[self.admin.pk]), {
            "first_name": "Admin", "last_name": "", "email": "admin@uni.edu.co", "rol": "ESTUDIANTE",
            "codigo": "", "telefono": "", "dependencia": "", "is_active": "on"}, follow=True)
        self.assertContains(r, "No puedes desactivarte")
        c.post(reverse("usuario_alternar_activo", args=[self.admin.pk]))
        self.admin.refresh_from_db()
        self.assertTrue(self.admin.is_active)

    def test_desactivar_y_activar(self):
        c = self.entrar(self.admin)
        c.post(reverse("usuario_alternar_activo", args=[self.est.pk]))
        self.est.refresh_from_db()
        self.assertFalse(self.est.is_active)
        c.post(reverse("usuario_alternar_activo", args=[self.est.pk]))
        self.est.refresh_from_db()
        self.assertTrue(self.est.is_active)

    def test_busqueda_y_filtro_de_usuarios(self):
        c = self.entrar(self.admin)
        r = c.get(reverse("usuario_lista"), {"q": "func2"})
        self.assertContains(r, "func2")
        self.assertNotContains(r, ">est2<")
        self.assertContains(c.get(reverse("usuario_lista"), {"rol": "SUPERVISOR"}), "sup")

    def test_editar_correo_duplicado(self):
        r = self.entrar(self.admin).post(reverse("usuario_editar", args=[self.est.pk]), {
            "first_name": "Est", "email": "sup@uni.edu.co", "rol": "ESTUDIANTE", "codigo": "E001",
            "telefono": "", "dependencia": "", "is_active": "on"})
        self.assertContains(r, "Ya existe un usuario con este correo")

    def test_perfil_y_cambio_de_clave(self):
        c = self.entrar(self.est)
        self.assertContains(c.get(reverse("perfil")), "est@uni.edu.co")
        r = c.post(reverse("cambiar_clave"), {"old_password": "Clave-Segura-123",
                                               "new_password1": "Otra-Clave-Mas-Larga-7",
                                               "new_password2": "Otra-Clave-Mas-Larga-7"})
        self.assertRedirects(r, reverse("perfil"))
        self.est.refresh_from_db()
        self.assertTrue(self.est.check_password("Otra-Clave-Mas-Larga-7"))


class CategoriaVistasTests(BaseTest):
    def test_crud_de_categorias(self):
        c = self.entrar(self.admin)
        c.post(reverse("categoria_crear"), {"nombre": "Biblioteca", "descripcion": "Libros", "sla_horas": 10, "activa": "on"})
        cat = Categoria.objects.get(nombre="Biblioteca")
        c.post(reverse("categoria_editar", args=[cat.pk]), {"nombre": "Biblioteca central", "descripcion": "", "sla_horas": 12, "activa": "on"})
        cat.refresh_from_db()
        self.assertEqual((cat.nombre, cat.sla_horas), ("Biblioteca central", 12))
        c.post(reverse("categoria_alternar", args=[cat.pk]))
        cat.refresh_from_db()
        self.assertFalse(cat.activa)
        self.assertContains(c.get(reverse("categoria_lista")), "Biblioteca central")

    def test_nombre_duplicado_y_sla_invalido(self):
        c = self.entrar(self.admin)
        r = c.post(reverse("categoria_crear"), {"nombre": "Soporte", "sla_horas": 5})
        self.assertContains(r, "Ya existe una categoría", status_code=200)
        r = c.post(reverse("categoria_crear"), {"nombre": "Otra", "sla_horas": 0})
        self.assertFalse(Categoria.objects.filter(nombre="Otra").exists())

    def test_no_se_puede_eliminar_categoria_con_solicitudes(self):
        from django.db.models import ProtectedError
        self.nueva()
        with self.assertRaises(ProtectedError):
            self.cat.delete()


class ReporteTests(BaseTest):
    def setUp(self):
        self.a = self.cerrada()
        self.b = self.nueva(prioridad="URGENTE", solicitante=self.est2)
        servicios.cambiar_estado(self.sup, self.b, "RECHAZADA", motivo="Fuera de alcance")
        self.c = self.asignada()

    def test_estadisticas_generales(self):
        st = estadisticas(Solicitud.objects.all())
        self.assertEqual(st["total"], 3)
        self.assertEqual(st["resueltas"], 1)
        self.assertEqual(st["cumplimiento_sla"], 100.0)
        self.assertIsNotNone(st["promedio_horas"])
        self.assertEqual({f["nombre"] for f in st["por_estado"]}, {"Cerrada", "Rechazada", "Asignada"})
        self.assertEqual(sum(f["n"] for f in st["por_categoria"]), 3)

    def test_estadisticas_vacias(self):
        st = estadisticas(Solicitud.objects.none())
        self.assertEqual(st["total"], 0)
        self.assertIsNone(st["cumplimiento_sla"])
        self.assertIsNone(st["promedio_horas"])

    def test_filtros_combinados(self):
        f = lambda **d: filtrar(d).count()
        self.assertEqual(f(estado="CERRADA"), 1)
        self.assertEqual(f(prioridad="URGENTE"), 1)
        self.assertEqual(f(categoria=self.cat), 3)
        self.assertEqual(f(responsable=self.func), 2)
        self.assertEqual(f(desde=date.today(), hasta=date.today()), 3)
        self.assertEqual(f(desde=date.today() + timedelta(days=1)), 0)
        self.assertEqual(f(hasta=date.today() - timedelta(days=1)), 0)

    def test_filtro_rechaza_rango_invertido(self):
        form = FiltroReporteForm({"desde": "2026-12-01", "hasta": "2026-01-01"})
        self.assertFalse(form.is_valid())

    def test_vista_reporte_supervisor(self):
        r = self.entrar(self.sup).get(reverse("reporte"), {"estado": "CERRADA"})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.context["stats"]["total"], 1)
        self.assertContains(r, "Cumplimiento de SLA")

    def test_vista_reporte_con_filtro_invalido_no_rompe(self):
        r = self.entrar(self.sup).get(reverse("reporte"), {"desde": "2026-12-01", "hasta": "2026-01-01"})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.context["stats"]["total"], 3)

    def test_exportar_csv(self):
        r = self.entrar(self.admin).get(reverse("reporte_csv"), {"estado": "CERRADA"})
        self.assertEqual(r["Content-Type"], "text/csv; charset=utf-8")
        filas = list(csv.reader(io.StringIO(r.content.decode("utf-8-sig"))))
        self.assertEqual(len(filas), 2)
        self.assertEqual(filas[1][0], self.a.codigo)
        self.assertEqual(filas[0][0], "Código")

    def test_csv_prohibido_para_estudiante(self):
        self.assertEqual(self.entrar(self.est).get(reverse("reporte_csv")).status_code, 403)
