from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.db.models import Count, Q
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from accounts.models import Rol
from accounts.permisos import rol_requerido

from . import servicios
from .forms import (AsignarForm, CambioEstadoForm, CategoriaForm, FiltroSolicitudForm,
                    ObservacionForm, SolicitudForm)
from .models import Categoria, Estado, Notificacion, Solicitud
from .servicios import ReglaNegocioError
from .states import estado_de


def _solicitud_visible_o_403(request, pk):
    """RN-09: cualquier acceso a una solicitud ajena devuelve 403 (no 404 informativo)."""
    solicitud = get_object_or_404(Solicitud.objects.select_related(
        "solicitante", "categoria", "responsable"), pk=pk)
    if not servicios.solicitudes_visibles(request.user).filter(pk=pk).exists():
        raise PermissionDenied("No tienes permiso para ver esta solicitud.")
    return solicitud


@login_required
def dashboard(request):
    qs = servicios.solicitudes_visibles(request.user)
    por_estado = {e["estado"]: e["n"] for e in qs.values("estado").annotate(n=Count("id"))}
    tarjetas = [(label, por_estado.get(cod, 0), cod) for cod, label in Estado.choices]
    recientes = qs[:6]
    vencidas = [s for s in qs.exclude(estado__in=[Estado.CERRADA, Estado.RECHAZADA, Estado.RESUELTA])
                if s.estado_sla == "VENCIDA"]
    return render(request, "solicitudes/dashboard.html", {
        "tarjetas": tarjetas, "recientes": recientes, "total": qs.count(),
        "vencidas": vencidas[:5], "n_vencidas": len(vencidas),
        "sin_asignar": qs.filter(estado=Estado.REGISTRADA).count() if request.user.es_gestor else None,
    })


@login_required
def solicitud_lista(request):
    qs = servicios.solicitudes_visibles(request.user)
    form = FiltroSolicitudForm(request.GET or None)
    if form.is_valid():
        d = form.cleaned_data
        if d["q"]:
            qs = qs.filter(Q(codigo__icontains=d["q"]) | Q(titulo__icontains=d["q"])
                           | Q(descripcion__icontains=d["q"]))
        if d["estado"]:
            qs = qs.filter(estado=d["estado"])
        if d["categoria"]:
            qs = qs.filter(categoria=d["categoria"])
        if d["prioridad"]:
            qs = qs.filter(prioridad=d["prioridad"])
    pagina = Paginator(qs, 10).get_page(request.GET.get("page"))
    params = request.GET.copy()
    params.pop("page", None)
    titulo = {Rol.ESTUDIANTE: "Mis solicitudes", Rol.FUNCIONARIO: "Solicitudes asignadas"}.get(
        request.user.rol, "Todas las solicitudes")
    return render(request, "solicitudes/solicitud_lista.html", {
        "pagina": pagina, "form": form, "titulo": titulo, "params": params.urlencode(),
    })


@rol_requerido(Rol.ESTUDIANTE, Rol.ADMINISTRADOR, Rol.SUPERVISOR)
def solicitud_crear(request):
    form = SolicitudForm(request.POST or None, usuario=request.user)
    if request.method == "POST" and form.is_valid():
        d = form.cleaned_data
        try:
            solicitud = servicios.registrar_solicitud(
                request.user, categoria=d["categoria"], titulo=d["titulo"],
                descripcion=d["descripcion"], prioridad=d["prioridad"],
                canal=d.get("canal") or "WEB", solicitante=d.get("solicitante"),
            )
        except ReglaNegocioError as e:
            messages.error(request, str(e))
        else:
            messages.success(request, f"Solicitud {solicitud.codigo} registrada correctamente.")
            return redirect("solicitud_detalle", pk=solicitud.pk)
    return render(request, "solicitudes/solicitud_form.html", {"form": form})


@login_required
def solicitud_detalle(request, pk):
    solicitud = _solicitud_visible_o_403(request, pk)
    usuario = request.user
    destinos = estado_de(solicitud).destinos_para(usuario, solicitud)
    puede_asignar = usuario.es_gestor and solicitud.es_modificable and solicitud.estado != Estado.RESUELTA
    puede_observar = (solicitud.es_modificable and (
        usuario.es_gestor or (usuario.es_funcionario and solicitud.responsable_id == usuario.id)))
    return render(request, "solicitudes/solicitud_detalle.html", {
        "s": solicitud,
        "movimientos": solicitud.movimientos.select_related("usuario"),
        "observaciones": solicitud.observaciones.select_related("autor"),
        "form_estado": CambioEstadoForm(destinos=[d for d in destinos if d != Estado.ASIGNADA]) if destinos else None,
        "hay_destinos": any(d != Estado.ASIGNADA for d in destinos),
        "form_asignar": AsignarForm() if puede_asignar else None,
        "form_obs": ObservacionForm() if puede_observar else None,
    })


@login_required
@require_POST
def solicitud_asignar(request, pk):
    solicitud = _solicitud_visible_o_403(request, pk)
    form = AsignarForm(request.POST)
    if form.is_valid():
        try:
            servicios.asignar_responsable(request.user, solicitud, form.cleaned_data["responsable"],
                                          form.cleaned_data["motivo"])
            messages.success(request, "Responsable asignado correctamente.")
        except ReglaNegocioError as e:
            messages.error(request, str(e))
    else:
        messages.error(request, "Selecciona un funcionario válido.")
    return redirect("solicitud_detalle", pk=pk)


@login_required
@require_POST
def solicitud_cambiar_estado(request, pk):
    solicitud = _solicitud_visible_o_403(request, pk)
    destino = request.POST.get("destino", "")
    try:
        servicios.cambiar_estado(
            request.user, solicitud, destino,
            motivo=request.POST.get("motivo", ""), solucion=request.POST.get("solucion", ""),
        )
        messages.success(request, f"Estado actualizado a «{Estado(destino).label}».")
    except (ReglaNegocioError, ValueError) as e:
        messages.error(request, str(e) if isinstance(e, ReglaNegocioError) else "Estado inválido.")
    return redirect("solicitud_detalle", pk=pk)


@login_required
@require_POST
def solicitud_observar(request, pk):
    solicitud = _solicitud_visible_o_403(request, pk)
    try:
        servicios.agregar_observacion(request.user, solicitud, request.POST.get("texto", ""))
        messages.success(request, "Observación registrada.")
    except ReglaNegocioError as e:
        messages.error(request, str(e))
    return redirect("solicitud_detalle", pk=pk)


# --- Notificaciones -------------------------------------------------------------------------
@login_required
def notificacion_lista(request):
    qs = request.user.notificaciones.select_related("solicitud")
    pagina = Paginator(qs, 15).get_page(request.GET.get("page"))
    return render(request, "solicitudes/notificaciones.html", {"pagina": pagina})


@login_required
@require_POST
def notificacion_leer(request, pk):
    n = get_object_or_404(Notificacion, pk=pk, destinatario=request.user)
    n.leida = True
    n.save(update_fields=["leida"])
    return redirect("solicitud_detalle", pk=n.solicitud_id)


@login_required
@require_POST
def notificacion_leer_todas(request):
    request.user.notificaciones.filter(leida=False).update(leida=True)
    return redirect("notificacion_lista")


# --- Categorías (solo administrador) ---------------------------------------------------------
@rol_requerido(Rol.ADMINISTRADOR)
def categoria_lista(request):
    return render(request, "solicitudes/categoria_lista.html", {
        "categorias": Categoria.objects.annotate(total=Count("solicitudes"))})


@rol_requerido(Rol.ADMINISTRADOR)
def categoria_crear(request):
    form = CategoriaForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, "Categoría creada correctamente.")
        return redirect("categoria_lista")
    return render(request, "solicitudes/categoria_form.html", {"form": form, "titulo": "Nueva categoría"})


@rol_requerido(Rol.ADMINISTRADOR)
def categoria_editar(request, pk):
    categoria = get_object_or_404(Categoria, pk=pk)
    form = CategoriaForm(request.POST or None, instance=categoria)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, "Categoría actualizada correctamente.")
        return redirect("categoria_lista")
    return render(request, "solicitudes/categoria_form.html", {
        "form": form, "titulo": f"Editar categoría: {categoria.nombre}"})


@rol_requerido(Rol.ADMINISTRADOR)
@require_POST
def categoria_alternar(request, pk):
    """Las categorías con solicitudes no se eliminan (integridad): solo se desactivan."""
    categoria = get_object_or_404(Categoria, pk=pk)
    categoria.activa = not categoria.activa
    categoria.save(update_fields=["activa"])
    messages.success(request, f"Categoría {'activada' if categoria.activa else 'desactivada'}.")
    return redirect("categoria_lista")
