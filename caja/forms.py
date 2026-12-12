import re

from django import forms
from django.contrib.auth import get_user_model
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.utils import timezone

from .models import Categoria, Config, Menu, Producto, Venta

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


class MenuForm(forms.ModelForm):
    class Meta:
        model = Menu
        fields = ["nombre", "descripcion", "precio_especial", "activo"]
        widgets = {"descripcion": forms.Textarea(attrs={"rows": 2})}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["precio_especial"].widget.attrs.update(min=1, max=PRECIO_MAX)
        self.fields["precio_especial"].help_text = "Déjalo vacío para vender al precio normal (la suma de los productos)."

    def clean_nombre(self):
        nombre = " ".join(self.cleaned_data["nombre"].split())
        if Menu.objects.filter(nombre__iexact=nombre).exclude(pk=self.instance.pk).exists():
            raise forms.ValidationError("Ya existe un menú con ese nombre.")
        return nombre

    def clean_precio_especial(self):
        v = self.cleaned_data.get("precio_especial")
        if v is not None and not 1 <= v <= PRECIO_MAX:
            raise forms.ValidationError(f"Ingresa un precio entre $1 y ${PRECIO_MAX:,}".replace(",", "."))
        return v


def parsear_componentes(valores, cantidades):
    """Filas del editor: valor 'ID' (producto) o 'ID:v' (su variante) + cantidad.
    Devuelve ([(producto, usa_variante, cantidad)], [errores]). Las filas repetidas se suman."""
    errores, acumulado = [], {}
    for v, c in zip(valores, cantidades):
        if not v.strip() and not c.strip():
            continue
        pid, _, var = v.strip().partition(":")
        try:
            clave, cant = (int(pid), var == "v"), int(c)
        except ValueError:
            errores.append("Hay una fila incompleta: elige un producto y una cantidad.")
            continue
        acumulado[clave] = acumulado.get(clave, 0) + cant
    productos = Producto.objects.in_bulk({pid for pid, _ in acumulado})
    lista = []
    for (pid, var), cant in acumulado.items():
        p = productos.get(pid)
        if p is None:
            errores.append("Uno de los productos ya no existe.")
            continue
        unit = p.var_precio if var and p.var_nombre else (None if var else p.precio)
        if not 1 <= cant <= 99:
            errores.append("Las cantidades deben estar entre 1 y 99.")
        elif unit is None or unit < 1:
            errores.append(f"«{p.nombre}» no tiene un precio válido.")
        else:
            lista.append((p, var, cant))
    if not lista and not errores:
        errores.append("Agrega al menos un producto al menú.")
    return lista, list(dict.fromkeys(errores))


# ------------------------------ USUARIOS ------------------------------
User = get_user_model()


def motivo_bloqueo(usuario, actual, pierde_admin):
    """Texto si no se puede quitar el acceso de administrador (o desactivar) a `usuario`; None si se puede."""
    if not pierde_admin:
        return None
    if usuario.pk == actual.pk:
        return "No puedes quitarte el acceso de administrador ni desactivar tu propia cuenta."
    if usuario.is_staff and usuario.is_active and not User.objects.filter(
            is_staff=True, is_active=True).exclude(pk=usuario.pk).exists():
        return "Debe quedar al menos un administrador activo."
    return None


class UsuarioForm(forms.ModelForm):
    ROLES = [("trabajador", "Trabajador: vende y consulta boletas"), ("administrador", "Administrador: acceso completo")]
    rol = forms.ChoiceField(choices=ROLES)
    password1 = forms.CharField(label="Contraseña", required=False,
                                widget=forms.PasswordInput(attrs={"autocomplete": "new-password"}))
    password2 = forms.CharField(label="Repetir contraseña", required=False,
                                widget=forms.PasswordInput(attrs={"autocomplete": "new-password"}))

    class Meta:
        model = User
        fields = ["username", "first_name", "is_active"]
        labels = {"username": "Usuario", "first_name": "Nombre", "is_active": "Cuenta activa"}
        help_texts = {"username": "Solo letras, números y @/./+/-/_"}

    field_order = ["username", "first_name", "rol", "password1", "password2", "is_active"]

    def __init__(self, *args, actual=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.actual = actual
        self.fields["first_name"].required = True
        if self.instance.pk:
            self.fields["rol"].initial = "administrador" if self.instance.is_staff else "trabajador"
            self.fields["password1"].help_text = "Déjala vacía para no cambiarla."
        else:
            self.fields["rol"].initial = "trabajador"

    def clean_username(self):
        u = self.cleaned_data["username"]
        if User.objects.filter(username__iexact=u).exclude(pk=self.instance.pk).exists():
            raise ValidationError("Ya existe un usuario con ese nombre.")
        return u

    def clean(self):
        datos = super().clean()
        p1, p2 = datos.get("password1", ""), datos.get("password2", "")
        if not self.instance.pk and not p1:
            self.add_error("password1", "Define una contraseña.")
        elif p1 or p2:
            if p1 != p2:
                self.add_error("password2", "Las contraseñas no coinciden.")
            else:
                try:
                    validate_password(p1, user=self.instance)
                except ValidationError as e:
                    self.add_error("password1", e)
        if self.instance.pk:
            rol, activo = datos.get("rol"), datos.get("is_active")
            if self.instance.is_superuser and rol == "trabajador":
                self.add_error("rol", "Esta cuenta es superusuario: debe seguir siendo administrador.")
            pierde = self.instance.is_staff and (rol != "administrador" or not activo)
            if self.actual is not None:
                msg = motivo_bloqueo(self.instance, self.actual, pierde)
                if msg:
                    raise ValidationError(msg)
        return datos

    def save(self, commit=True):
        u = super().save(commit=False)
        u.is_staff = self.cleaned_data["rol"] == "administrador" or u.is_superuser
        if self.cleaned_data.get("password1"):
            u.set_password(self.cleaned_data["password1"])
        if commit:
            u.save()
        return u


# ------------------------------ CONFIGURACIÓN ------------------------------
class AnularForm(forms.Form):
    """Anulación de una venta: exige un motivo y deja registrado quién y cuándo. La venta nunca se borra."""
    motivo = forms.CharField(label="Motivo de la anulación", max_length=200,
                             widget=forms.TextInput(attrs={"placeholder": "Ej.: producto equivocado, cliente se arrepintió"}),
                             help_text="Obligatorio. Queda guardado junto con tu usuario y la fecha.")

    def __init__(self, *args, venta, usuario, **kwargs):
        super().__init__(*args, **kwargs)
        self.venta, self.usuario = venta, usuario

    def clean_motivo(self):
        motivo = " ".join(self.cleaned_data["motivo"].split())
        if len(motivo) < 5:
            raise ValidationError("Escribe un motivo de al menos 5 letras.")
        return motivo

    def _revisar(self, venta):
        if venta.anulada:
            raise ValidationError("Esta venta ya está anulada.")
        if venta.cierre_id:
            raise ValidationError(f"Esta venta ya pertenece al cierre de caja N° {venta.cierre_id} y no se puede anular. "
                                  "Un cierre es un registro cerrado.")

    def clean(self):
        datos = super().clean()
        self._revisar(self.venta)
        return datos

    def save(self):
        """Anula con una sola actualización condicionada: si entre tanto la venta se anuló o se cerró, no hace nada."""
        n = Venta.objects.filter(pk=self.venta.pk, anulada_en__isnull=True, cierre__isnull=True).update(
            anulada_en=timezone.now(), anulada_por=self.usuario, motivo_anulacion=self.cleaned_data["motivo"])
        venta = Venta.objects.get(pk=self.venta.pk)
        if not n:
            self._revisar(venta)
        return venta


class ConfigForm(forms.ModelForm):
    class Meta:
        model = Config
        fields = ["nombre_negocio", "nombre_jefe", "rut", "id_fiscal_etiqueta", "direccion", "telefono", "contacto",
                  "mensaje_final", "moneda_simbolo", "moneda_antes", "separador_miles", "iva_pct", "impuesto_nombre",
                  "impuesto_incluido", "papel", "imp_vid", "imp_pid", "descuentos_trabajadores"]

    def clean_iva_pct(self):
        v = self.cleaned_data["iva_pct"]
        if not 0 <= v <= 100:
            raise ValidationError("El porcentaje del impuesto debe estar entre 0 y 100.")
        return v

    def clean_moneda_simbolo(self):
        v = self.cleaned_data["moneda_simbolo"].strip()
        if not v:
            raise ValidationError("Escribe el símbolo de la moneda (por ejemplo $, S/, €).")
        return v

    def clean_impuesto_nombre(self):
        return self.cleaned_data["impuesto_nombre"].strip() or "Impuesto"

    def clean_id_fiscal_etiqueta(self):
        return self.cleaned_data["id_fiscal_etiqueta"].strip() or "ID fiscal"

    def _hex(self, campo):
        v = self.cleaned_data.get(campo, "").strip().lower().removeprefix("0x")
        if v and not re.fullmatch(r"[0-9a-f]{1,4}", v):
            raise ValidationError("Usa hasta 4 dígitos hexadecimales (0-9, a-f). Ej.: 04b8")
        return v

    def clean_imp_vid(self):
        return self._hex("imp_vid")

    def clean_imp_pid(self):
        return self._hex("imp_pid")

    def clean(self):
        datos = super().clean()
        if bool(datos.get("imp_vid")) != bool(datos.get("imp_pid")):
            self.add_error("imp_pid", "Completa el Vendor ID y el Product ID, o deja ambos vacíos.")
        return datos

    def clean_nombre_negocio(self):
        nombre = " ".join(self.cleaned_data["nombre_negocio"].split())
        if not nombre:
            raise ValidationError("El nombre del negocio es obligatorio.")
        return nombre


# ------------------------------ CIERRE DE CAJA ------------------------------
class CierreForm(forms.Form):
    fondo_inicial = forms.IntegerField(label="Fondo inicial en caja (efectivo)", required=False, min_value=0,
                                       max_value=PRECIO_MAX, initial=0)
    efectivo_contado = forms.IntegerField(label="Efectivo contado al cerrar (opcional)", required=False,
                                          min_value=0, max_value=PRECIO_MAX * 10)
    nota = forms.CharField(label="Nota del cierre (opcional)", required=False, max_length=200)
