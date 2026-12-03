"""Contrasenas, inicio de sesion con bloqueo, recuperacion de clave, CSRF y token entre gateway y modulos."""
import hashlib
import hmac
import os
import secrets
from datetime import datetime, timedelta

from .db import a_datetime, a_texto_fecha
from .reglas import validar_password

ITERACIONES = 600_000          # PBKDF2-HMAC-SHA256; las pruebas lo bajan para ir mas rapido
MAX_INTENTOS, BLOQUEO_MIN = 5, 15
GENERICO = "Credenciales invalidas"


# ---------- contrasenas ----------
def hashear_password(clave, sal=None, iteraciones=None):
    iteraciones = iteraciones or ITERACIONES
    sal = sal or os.urandom(16).hex()
    h = hashlib.pbkdf2_hmac("sha256", clave.encode(), sal.encode(), iteraciones).hex()
    return f"pbkdf2_sha256${iteraciones}${sal}${h}"


def verificar_password(clave, almacenado):
    try:
        _, it, sal, h = almacenado.split("$")
        calculado = hashlib.pbkdf2_hmac("sha256", clave.encode(), sal.encode(), int(it)).hex()
        return hmac.compare_digest(calculado, h)
    except Exception:
        return False


_HASH_FALSO = None


def _gastar_tiempo_de_hash(clave):
    """Cuando el correo no existe igual se calcula un hash, para que el tiempo no delate si la cuenta existe."""
    global _HASH_FALSO
    if _HASH_FALSO is None:
        _HASH_FALSO = hashear_password("cuenta-inexistente")
    verificar_password(clave, _HASH_FALSO)


# ---------- inicio de sesion ----------
def login_vulnerable(bd, correo):
    """MAL EJEMPLO, solo para la prueba PS-01: concatena la entrada en el SQL. No se usa en la aplicacion."""
    return bd.con.execute("SELECT id_usuario FROM usuario WHERE correo = '" + correo + "'").fetchall()


def buscar_usuario_activo(bd, correo):
    return bd.uno("SELECT id_usuario, password_hash, intentos_fallidos, bloqueado_hasta "
                  "FROM usuario WHERE correo = ? AND activo = 1", (correo,))


def intentar_login(bd, correo, clave, ahora):
    """Devuelve (ok, motivo, id_usuario). El mensaje al usuario es siempre generico salvo el bloqueo."""
    u = buscar_usuario_activo(bd, correo)
    if u is None:
        _gastar_tiempo_de_hash(clave)
        return False, "DESCONOCIDO", None
    bloqueado = a_datetime(u["bloqueado_hasta"])
    if bloqueado and ahora < bloqueado:
        return False, "BLOQUEADO", u["id_usuario"]
    if verificar_password(clave, u["password_hash"]):
        bd.ejecutar("UPDATE usuario SET intentos_fallidos = 0, bloqueado_hasta = NULL, ultimo_login = ? "
                    "WHERE id_usuario = ?", (a_texto_fecha(ahora), u["id_usuario"]))
        return True, "OK", u["id_usuario"]
    intentos = u["intentos_fallidos"] + 1
    hasta = a_texto_fecha(ahora + timedelta(minutes=BLOQUEO_MIN)) if intentos >= MAX_INTENTOS else None
    bd.ejecutar("UPDATE usuario SET intentos_fallidos = ?, bloqueado_hasta = ? WHERE id_usuario = ?",
                (intentos, hasta, u["id_usuario"]))
    return False, "CLAVE_INCORRECTA", u["id_usuario"]


# ---------- recuperacion / invitacion ----------
MENSAJE_RECUPERACION = "Si el correo existe, te enviamos un enlace para restablecer tu contrasena."


def _hash_token(raw):
    return hashlib.sha256(raw.encode()).hexdigest()


def crear_token(bd, id_usuario, ahora, minutos=30):
    """Devuelve el token en claro (para el correo). En la base solo queda su hash."""
    raw = secrets.token_urlsafe(32)
    bd.ejecutar("INSERT INTO token_recuperacion (id_usuario, hash_token, expira_en, usado, creado_en) "
                "VALUES (?, ?, ?, 0, ?)",
                (id_usuario, _hash_token(raw), a_texto_fecha(ahora + timedelta(minutes=minutos)), a_texto_fecha(ahora)))
    return raw


def solicitar_recuperacion(bd, correo, ahora):
    """Devuelve (mensaje, token_o_None). El mensaje es identico exista o no la cuenta."""
    u = bd.uno("SELECT id_usuario FROM usuario WHERE correo = ? AND activo = 1", (correo,))
    if not u:
        return MENSAJE_RECUPERACION, None
    return MENSAJE_RECUPERACION, crear_token(bd, u["id_usuario"], ahora)


def token_vigente(bd, raw, ahora):
    f = bd.uno("SELECT id_token, id_usuario, expira_en, usado FROM token_recuperacion WHERE hash_token = ?",
               (_hash_token(raw),))
    if not f or f["usado"] or ahora > a_datetime(f["expira_en"]):
        return None
    return f


def usar_token(bd, raw, nueva_clave, ahora):
    """Devuelve (ok, problemas)."""
    f = token_vigente(bd, raw, ahora)
    if not f:
        return False, ["El enlace no es valido o ya expiro."]
    correo = bd.escalar("SELECT correo FROM usuario WHERE id_usuario = ?", (f["id_usuario"],))
    problemas = validar_password(nueva_clave, correo)
    if problemas:
        return False, problemas
    bd.ejecutar("UPDATE usuario SET password_hash = ?, intentos_fallidos = 0, bloqueado_hasta = NULL WHERE id_usuario = ?",
                (hashear_password(nueva_clave), f["id_usuario"]))
    bd.ejecutar("UPDATE token_recuperacion SET usado = 1 WHERE id_token = ?", (f["id_token"],))
    return True, []


# ---------- CSRF ----------
def nuevo_csrf():
    return secrets.token_urlsafe(24)


def csrf_valido(esperado, recibido):
    return bool(esperado) and bool(recibido) and hmac.compare_digest(esperado, recibido)


# ---------- token firmado gateway -> modulos ----------
class TokenInvalido(Exception):
    pass


def emitir_token_servicio(sub, rol, secreto, ahora, ttl_s=60):
    cuerpo = f"{sub}|{rol}|{int((ahora + timedelta(seconds=ttl_s)).timestamp())}"
    return cuerpo + "|" + hmac.new(secreto.encode(), cuerpo.encode(), hashlib.sha256).hexdigest()


def verificar_token_servicio(token, secreto, ahora):
    try:
        sub, rol, exp, firma = token.split("|")
    except Exception:
        raise TokenInvalido("formato")
    esperado = hmac.new(secreto.encode(), f"{sub}|{rol}|{exp}".encode(), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(esperado, firma):
        raise TokenInvalido("firma")
    if ahora.timestamp() > int(exp):
        raise TokenInvalido("expirado")
    return {"sub": sub, "rol": rol}
