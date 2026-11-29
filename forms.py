from django import forms

from accounts.models import Rol, Usuario

from .models import Canal, Categoria, Estado, Prioridad


class SolicitudForm(forms.Form):
    titulo = forms.CharField(max_length=120, label="Asunto")
    categoria = forms.ModelChoiceField(queryset=Categoria.objects.none(), label="Categoría",
                                       empty_label="Seleccione una categoría")
    prioridad = forms.ChoiceField(choices=Prioridad.choices, initial=Prioridad.MEDIA)
    descripcion = forms.CharField(
        widget=forms.Textarea(attrs={"rows": 6}), label="Descripción", min_length=10,
        help_text="Describe tu solicitud con el mayor detalle posible (mínimo 10 caracteres).",
    )
    canal = forms.ChoiceField(choices=Canal.choices, initial=Canal.WEB, required=False)
    solicitante = forms.ModelChoiceField(queryset=Usuario.objects.none(), required=False,
                                         label="Solicitante", empty_label="Seleccione un estudiante")

    def __init__(self, *args, usuario, **kwargs):
        super().__init__(*args, **kwargs)
        self.usuario = usuario
        self.fields["categoria"].queryset = Categoria.objects.filter(activa=True)
        if usuario.es_gestor:
            self.fields["solicitante"].queryset = Usuario.objects.filter(
                rol=Rol.ESTUDIANTE, is_active=True)
            self.fields["solicitante"].required = True
            self.fields["solicitante"].label_from_instance = (
                lambda u: f"{u.nombre_completo} · {u.codigo or u.username}")
        else:
            del self.fields["solicitante"]
            del self.fields["canal"]


class AsignarForm(forms.Form):
    responsable = forms.ModelChoiceField(queryset=Usuario.objects.none(), label="Funcionario responsable",
                                         empty_label="Seleccione un funcionario")
    motivo = forms.CharField(required=False, label="Motivo (opcional)",
                             widget=forms.Textarea(attrs={"rows": 2}))

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["responsable"].queryset = Usuario.objects.filter(
            rol=Rol.FUNCIONARIO, is_active=True)
        self.fields["responsable"].label_from_instance = (
            lambda u: f"{u.nombre_completo} · {u.dependencia}" if u.dependencia else u.nombre_completo)


class CambioEstadoForm(forms.Form):
    destino = forms.ChoiceField(label="Nuevo estado")
    motivo = forms.CharField(required=False, label="Motivo / observación",
                             widget=forms.Textarea(attrs={"rows": 2}))
    solucion = forms.CharField(required=False, label="Solución aplicada (obligatoria al resolver)",
                               widget=forms.Textarea(attrs={"rows": 3}))

    def __init__(self, *args, destinos=(), **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["destino"].choices = [(d, Estado(d).label) for d in destinos]


class ObservacionForm(forms.Form):
    texto = forms.CharField(label="Observación", widget=forms.Textarea(attrs={"rows": 3}))


class CategoriaForm(forms.ModelForm):
    class Meta:
        model = Categoria
        fields = ["nombre", "descripcion", "sla_horas", "activa"]
        labels = {"descripcion": "Descripción"}
        error_messages = {"nombre": {"unique": "Ya existe una categoría con este nombre."}}

    def clean_sla_horas(self):
        horas = self.cleaned_data["sla_horas"]
        if horas < 1:
            raise forms.ValidationError("El tiempo de respuesta debe ser de al menos 1 hora.")
        return horas


class FiltroSolicitudForm(forms.Form):
    q = forms.CharField(required=False, label="Buscar")
    estado = forms.ChoiceField(required=False, choices=[("", "Todos los estados")] + Estado.choices)
    categoria = forms.ModelChoiceField(required=False, queryset=Categoria.objects.all(),
                                       empty_label="Todas las categorías")
    prioridad = forms.ChoiceField(required=False,
                                  choices=[("", "Todas las prioridades")] + Prioridad.choices)
