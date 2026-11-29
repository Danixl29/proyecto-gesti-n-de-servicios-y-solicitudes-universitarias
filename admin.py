from django.contrib import admin

from .models import Categoria, Movimiento, Notificacion, Observacion, Solicitud

admin.site.register(Categoria)
admin.site.register(Solicitud)
admin.site.register(Movimiento)
admin.site.register(Observacion)
admin.site.register(Notificacion)
