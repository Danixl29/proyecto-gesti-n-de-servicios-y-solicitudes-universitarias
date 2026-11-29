def notificaciones(request):
    """Contador de notificaciones sin leer para la barra lateral."""
    user = getattr(request, "user", None)
    if user is not None and user.is_authenticated:
        return {"no_leidas": user.notificaciones.filter(leida=False).count()}
    return {"no_leidas": 0}
