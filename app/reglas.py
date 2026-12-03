"""Validaciones y reglas de negocio del sitio de RG Beauty Spa.

Todo lo que entra por un formulario pasa por aqui antes de tocar la base de datos
o de enviarse a otro modulo.
"""
import html
import re
import unicodedata
from html.parser import HTMLParser


class ReglaNegocioError(ValueError):
    """Una regla del negocio impide la operacion (mensaje apto para mostrar)."""


class PermisoDenegado(Exception):
    """El usuario no tiene el permiso que exige la accion."""


# ---------- RUT, telefono, correo ----------
def _digito_verificador(cuerpo):
    suma, mult = 0, 2
    for d in reversed(cuerpo):
        suma += int(d) * mult
        mult = 2 if mult == 7 else mult + 1
    r = 11 - (suma % 11)
    return "0" if r == 11 else "K" if r == 10 else str(r)


def validar_rut(rut):
    if not isinstance(rut, str):
        return False
    limpio = rut.replace(".", "").replace("-", "").strip().upper()
    return re.fullmatch(r"\d{7,8}[\dK]", limpio) is not None and _digito_verificador(limpio[:-1]) == limpio[-1]


def validar_telefono_cl(tel):
    return re.fullmatch(r"(\+?56)?9\d{8}", re.sub(r"[\s\-]", "", tel or "")) is not None


def validar_correo(correo):
    return (isinstance(correo, str) and len(correo) <= 120 and
            re.fullmatch(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9\-]+(\.[A-Za-z0-9\-]+)*\.[A-Za-z]{2,}", correo) is not None)


def validar_nombre(texto, minimo=2, maximo=80):
    t = (texto or "").strip()
    return minimo <= len(t) <= maximo and not re.search(r"[<>]", t)


# ---------- contrasenas ----------
COMUNES = {"password123", "1234567890", "qwertyuiop", "contrasena1", "rgbeauty123", "admin12345", "abc1234567"}


def validar_password(clave, correo=""):
    """Devuelve la lista de problemas de la clave (vacia si es aceptable)."""
    problemas = []
    if not isinstance(clave, str) or len(clave) < 10:
        problemas.append("minimo 10 caracteres")
    if isinstance(clave, str):
        if not re.search(r"[A-Za-z]", clave) or not re.search(r"\d", clave):
            problemas.append("debe combinar letras y numeros")
        if clave.lower() in COMUNES:
            problemas.append("clave demasiado comun")
        local = (correo or "").split("@")[0].lower()
        if len(local) >= 4 and local in clave.lower():
            problemas.append("no debe contener el correo")
    return problemas


# ---------- carrito ----------
def validar_cantidad(valor, maximo=10):
    try:
        n = int(valor)
    except (TypeError, ValueError):
        raise ReglaNegocioError("La cantidad debe ser un numero entero.")
    if not 1 <= n <= maximo:
        raise ReglaNegocioError(f"La cantidad debe estar entre 1 y {maximo}.")
    return n


# ---------- contenido editable ----------
def slugify(titulo):
    t = unicodedata.normalize("NFKD", titulo).encode("ascii", "ignore").decode().lower()
    return re.sub(r"-+", "-", re.sub(r"[^a-z0-9]+", "-", t)).strip("-")


PERMITIDAS = {"p", "b", "strong", "i", "em", "ul", "ol", "li", "a", "h2", "h3", "br"}


class _Sanitizador(HTMLParser):
    """Deja pasar solo etiquetas de una lista corta y descarta atributos peligrosos."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.salida, self.omitir = [], 0

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style"):
            self.omitir += 1
            return
        if self.omitir or tag not in PERMITIDAS:
            return
        if tag == "a":
            href = (dict(attrs).get("href") or "").strip()
            if href.lower().startswith(("http://", "https://", "mailto:", "/")):
                self.salida.append(f'<a href="{html.escape(href, quote=True)}" rel="noopener noreferrer">')
            else:
                self.salida.append("<a>")
        else:
            self.salida.append(f"<{tag}>")

    def handle_endtag(self, tag):
        if tag in ("script", "style"):
            self.omitir = max(0, self.omitir - 1)
            return
        if not self.omitir and tag in PERMITIDAS and tag != "br":
            self.salida.append(f"</{tag}>")

    def handle_data(self, d):
        if not self.omitir:
            self.salida.append(html.escape(d))


def sanitizar_html(texto):
    s = _Sanitizador()
    s.feed(texto or "")
    s.close()
    return "".join(s.salida)


# ---------- estados de pagina ----------
TRANSICIONES = {
    ("BORRADOR", "EN_REVISION"): "CONTENIDO_EDITAR",
    ("EN_REVISION", "PUBLICADA"): "CONTENIDO_PUBLICAR",
    ("EN_REVISION", "BORRADOR"): "CONTENIDO_PUBLICAR",
    ("PUBLICADA", "BORRADOR"): "CONTENIDO_PUBLICAR",
}


def permiso_requerido(actual, nuevo):
    if (actual, nuevo) not in TRANSICIONES:
        raise ReglaNegocioError(f"Transicion no permitida: {actual} -> {nuevo}")
    return TRANSICIONES[(actual, nuevo)]
