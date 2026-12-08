from django import forms

from .models import Categoria, Producto

PRECIO_MAX = 9_999_999


def siguiente_codigo():
    """Siguiente código numérico libre: 001, 002..."""
    usados = set(Producto.objects.values_list("codigo", flat=True))
    n = max((int(c) for c in usados if c.isdigit()), default=0) + 1
    while f"{n:03d}" in usados:
        n += 1
    return f"{n:03d}"


class ProductoForm(forms.ModelForm):
    class Meta:
        model = Producto
        fields = ["nombre", "categoria", "precio", "descripcion", "codigo", "var_nombre", "var_precio", "activo"]
        widgets = {"descripcion": forms.Textarea(attrs={"rows": 2})}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["codigo"].required = False
        self.fields["codigo"].label = "Código"
        self.fields["codigo"].help_text = "Déjalo vacío para asignar uno automático."
        self.fields["categoria"].empty_label = "Sin categoría"
        self.fields["precio"].widget.attrs.update(min=1, max=PRECIO_MAX)
        self.fields["var_precio"].widget.attrs.update(min=1, max=PRECIO_MAX)
        self.fields["var_nombre"].help_text = "Opcional. Ej.: «solo porción». Se vende como una opción aparte."

    def clean_nombre(self):
        return " ".join(self.cleaned_data["nombre"].split())

    def _validar_precio(self, campo):
        valor = self.cleaned_data.get(campo)
        if valor is not None and not 1 <= valor <= PRECIO_MAX:
            raise forms.ValidationError(f"Ingresa un precio entre $1 y ${PRECIO_MAX:,}".replace(",", "."))
        return valor

    def clean_precio(self):
        return self._validar_precio("precio")

    def clean_var_precio(self):
        return self._validar_precio("var_precio")

    def clean(self):
        datos = super().clean()
        codigo = (datos.get("codigo") or "").strip()
        datos["codigo"] = codigo or siguiente_codigo()
        nombre, precio = (datos.get("var_nombre") or "").strip(), datos.get("var_precio")
        datos["var_nombre"] = nombre
        if bool(nombre) != (precio is not None):
            self.add_error("var_precio" if nombre else "var_nombre",
                           "La variante necesita nombre y precio, o ninguno de los dos.")
        return datos


class CategoriaForm(forms.ModelForm):
    class Meta:
        model = Categoria
        fields = ["nombre"]

    def clean_nombre(self):
        nombre = " ".join(self.cleaned_data["nombre"].split())
        repetida = Categoria.objects.filter(nombre__iexact=nombre).exclude(pk=self.instance.pk)
        if repetida.exists():
            raise forms.ValidationError("Ya existe una categoría con ese nombre.")
        return nombre
