from django.test import TestCase

from accounts.models import Rol, Usuario
from solicitudes import servicios
from solicitudes.models import Categoria


class BaseTest(TestCase):
    """Crea un usuario por rol, una segunda cuenta de estudiante y funcionario, y una categoría."""

    @classmethod
    def setUpTestData(cls):
        def crear(username, rol, **extra):
            u = Usuario.objects.create(username=username, rol=rol, first_name=username.capitalize(),
                                       email=f"{username}@uni.edu.co", **extra)
            u.set_password("Clave-Segura-123")
            u.save()
            return u

        cls.admin = crear("admin", Rol.ADMINISTRADOR, is_staff=True)
        cls.sup = crear("sup", Rol.SUPERVISOR)
        cls.func = crear("func", Rol.FUNCIONARIO)
        cls.func2 = crear("func2", Rol.FUNCIONARIO)
        cls.est = crear("est", Rol.ESTUDIANTE, codigo="E001")
        cls.est2 = crear("est2", Rol.ESTUDIANTE, codigo="E002")
        cls.cat = Categoria.objects.create(nombre="Soporte", sla_horas=24)

    def nueva(self, solicitante=None, **kw):
        datos = dict(categoria=self.cat, titulo="No puedo entrar", prioridad="MEDIA",
                     descripcion="No puedo ingresar a la plataforma desde ayer.")
        datos.update(kw)
        return servicios.registrar_solicitud(solicitante or self.est, **datos)

    def asignada(self, **kw):
        s = self.nueva(**kw)
        servicios.asignar_responsable(self.sup, s, self.func)
        return s

    def en_proceso(self):
        s = self.asignada()
        servicios.cambiar_estado(self.func, s, "EN_PROCESO", motivo="Empiezo")
        return s

    def resuelta(self):
        s = self.en_proceso()
        servicios.cambiar_estado(self.func, s, "RESUELTA", solucion="Se restableció el acceso del usuario.")
        return s

    def cerrada(self):
        s = self.resuelta()
        servicios.cambiar_estado(self.est, s, "CERRADA", motivo="Conforme")
        return s

    def entrar(self, usuario):
        self.client.force_login(usuario)
        return self.client
