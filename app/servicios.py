"""Logica de negocio del panel: permisos, auditoria, paginas y usuarios.

Cada funcion recibe la conexion (bd) y el usuario que actua; asi las reglas se prueban sin levantar la web.
"""
import json

from .db import a_texto_fecha
from .reglas import (PermisoDenegado, ReglaNegocioError, permiso_requerido, sanitizar_html, slugify,
                     validar_correo, validar_nombre)
from .seguridad import crear_token

ROLES_VALIDOS = ("DUENA", "ASISTENTE")


# ---------- permisos y auditoria ----------
def permisos_de(bd, id_usuario):
    filas = bd.todos(
        "SELECT DISTINCT p.codigo FROM usuario u "
        "JOIN usuario_rol ur ON ur.id_usuario = u.id_usuario "
        "JOIN rol_permiso rp ON rp.id_rol = ur.id_rol "
        "JOIN permiso p ON p.id_permiso = rp.id_permiso "
        "WHERE u.id_usuario = ? AND u.activo = 1", (id_usuario,))
    return {f["codigo"] for f in filas}


def rol_de(bd, id_usuario):
    return bd.escalar("SELECT r.nombre FROM usuario_rol ur JOIN rol r ON r.id_rol = ur.id_rol "
                      "WHERE ur.id_usuario = ?", (id_usuario,))


def auditar(bd, id_usuario, accion, entidad, id_entidad, detalle, ahora, ip="n/a"):
    bd.ejecutar("INSERT INTO auditoria (id_usuario, accion, entidad, id_entidad, detalle, ip_origen, fecha) "
                "VALUES (?, ?, ?, ?, ?, ?, ?)",
                (id_usuario, accion, entidad, id_entidad, (detalle or "")[:300], ip, a_texto_fecha(ahora)))


def exigir(bd, id_usuario, codigo, ahora=None, ip="n/a", entidad="sistema", id_entidad=None):
    """Lanza PermisoDenegado si falta el permiso. El intento queda auditado (y confirmado) antes de lanzar."""
    if codigo in permisos_de(bd, id_usuario):
        return
    if ahora is not None:
        auditar(bd, id_usuario, "ACCESO_DENEGADO", entidad, id_entidad, f"requiere {codigo}", ahora, ip)
        bd.commit()
    raise PermisoDenegado(codigo)


# ---------- paginas ----------
def listar_paginas(bd):
    return bd.todos("SELECT p.id_pagina, p.slug, p.titulo, p.estado, p.version, a.nombres AS autor "
                    "FROM pagina p JOIN usuario a ON a.id_usuario = p.id_autor ORDER BY p.id_pagina")


def obtener_pagina(bd, id_pagina):
    return bd.uno("SELECT * FROM pagina WHERE id_pagina = ?", (id_pagina,))


def bloques_de(bd, id_pagina):
    return bd.todos("SELECT orden, tipo, contenido FROM bloque_pagina WHERE id_pagina = ? ORDER BY orden", (id_pagina,))


def texto_de_bloques(bd, id_pagina):
    return "\n\n".join(b["contenido"] for b in bloques_de(bd, id_pagina))


def pagina_publica(bd, slug):
    p = bd.uno("SELECT id_pagina, slug, titulo FROM pagina WHERE slug = ? AND estado = 'PUBLICADA'", (slug,))
    if p:
        p["bloques"] = bloques_de(bd, p["id_pagina"])
    return p


def _guardar_bloques(bd, id_pagina, texto):
    bd.ejecutar("DELETE FROM bloque_pagina WHERE id_pagina = ?", (id_pagina,))
    partes = [sanitizar_html(p.strip()) for p in (texto or "").replace("\r", "").split("\n\n") if p.strip()]
    if not partes:
        raise ReglaNegocioError("La pagina necesita al menos un parrafo de texto.")
    if len(partes) > 20:
        raise ReglaNegocioError("Maximo 20 bloques por pagina.")
    for i, contenido in enumerate(partes, start=1):
        if len(contenido) > 4000:
            raise ReglaNegocioError("Un bloque supera los 4000 caracteres.")
        bd.ejecutar("INSERT INTO bloque_pagina (id_pagina, orden, tipo, contenido) VALUES (?, ?, 'TEXTO', ?)",
                    (id_pagina, i, contenido))


def _validar_titulo(titulo):
    t = (titulo or "").strip()
    if not validar_nombre(t, 3, 120):
        raise ReglaNegocioError("El titulo debe tener entre 3 y 120 caracteres y no puede incluir < ni >.")
    return t


def crear_pagina(bd, id_usuario, titulo, texto, ahora, ip="n/a"):
    exigir(bd, id_usuario, "CONTENIDO_EDITAR", ahora, ip, "pagina")
    titulo = _validar_titulo(titulo)
    base = slugify(titulo) or "pagina"
    slug, n = base, 2
    while bd.uno("SELECT 1 AS x FROM pagina WHERE slug = ?", (slug,)):
        slug, n = f"{base}-{n}", n + 1
    id_pagina = bd.insertar("INSERT INTO pagina (slug, titulo, estado, id_autor, version, creada_en) "
                            "VALUES (?, ?, 'BORRADOR', ?, 1, ?)", (slug, titulo, id_usuario, a_texto_fecha(ahora)), "id_pagina")
    _guardar_bloques(bd, id_pagina, texto)
    auditar(bd, id_usuario, "CREAR_PAGINA", "pagina", id_pagina, slug, ahora, ip)
    return id_pagina


def editar_pagina(bd, id_usuario, id_pagina, titulo, texto, ahora, ip="n/a"):
    exigir(bd, id_usuario, "CONTENIDO_EDITAR", ahora, ip, "pagina", id_pagina)
    p = obtener_pagina(bd, id_pagina)
    if not p:
        raise ReglaNegocioError("La pagina no existe.")
    if p["estado"] == "PUBLICADA":
        raise ReglaNegocioError("Para editar una pagina publicada primero hay que despublicarla (volver a borrador).")
    titulo = _validar_titulo(titulo)
    bd.ejecutar("UPDATE pagina SET titulo = ? WHERE id_pagina = ?", (titulo, id_pagina))
    _guardar_bloques(bd, id_pagina, texto)
    auditar(bd, id_usuario, "EDITAR_PAGINA", "pagina", id_pagina, "titulo y bloques", ahora, ip)


def cambiar_estado_pagina(bd, id_usuario, id_pagina, nuevo, ahora, ip="n/a"):
    p = obtener_pagina(bd, id_pagina)
    if not p:
        raise ReglaNegocioError("La pagina no existe.")
    actual = p["estado"]
    try:
        requerido = permiso_requerido(actual, nuevo)
    except ReglaNegocioError:
        auditar(bd, id_usuario, "TRANSICION_RECHAZADA", "pagina", id_pagina, f"{actual}->{nuevo}", ahora, ip)
        bd.commit()
        raise
    exigir(bd, id_usuario, requerido, ahora, ip, "pagina", id_pagina)
    if nuevo == "PUBLICADA":
        bd.ejecutar("UPDATE pagina SET estado = ?, id_publicador = ?, publicada_en = ?, version = version + 1 "
                    "WHERE id_pagina = ?", (nuevo, id_usuario, a_texto_fecha(ahora), id_pagina))
    else:
        bd.ejecutar("UPDATE pagina SET estado = ?, id_publicador = NULL, publicada_en = NULL, version = version + 1 "
                    "WHERE id_pagina = ?", (nuevo, id_pagina))
    auditar(bd, id_usuario, "PAGINA_" + nuevo, "pagina", id_pagina, f"{actual}->{nuevo}", ahora, ip)


# ---------- usuarios ----------
def listar_usuarios(bd):
    return bd.todos("SELECT u.id_usuario, u.correo, u.nombres, u.apellidos, u.activo, u.ultimo_login, r.nombre AS rol "
                    "FROM usuario u LEFT JOIN usuario_rol ur ON ur.id_usuario = u.id_usuario "
                    "LEFT JOIN rol r ON r.id_rol = ur.id_rol ORDER BY u.id_usuario")


def _duenas_activas(bd):
    return bd.escalar("SELECT COUNT(*) FROM usuario u JOIN usuario_rol ur ON ur.id_usuario = u.id_usuario "
                      "JOIN rol r ON r.id_rol = ur.id_rol WHERE r.nombre = 'DUENA' AND u.activo = 1")


def crear_usuario(bd, id_actor, correo, nombres, apellidos, rol, ahora, ip="n/a"):
    """Crea la cuenta con una clave inutilizable y devuelve el token de invitacion (vigente 48 horas)."""
    exigir(bd, id_actor, "USUARIO_GESTIONAR", ahora, ip, "usuario")
    correo = (correo or "").strip().lower()
    if not validar_correo(correo):
        raise ReglaNegocioError("El correo no tiene un formato valido.")
    if not validar_nombre(nombres) or not validar_nombre(apellidos):
        raise ReglaNegocioError("Nombres y apellidos deben tener entre 2 y 80 caracteres.")
    if rol not in ROLES_VALIDOS:
        raise ReglaNegocioError("El rol indicado no existe.")
    if bd.uno("SELECT 1 AS x FROM usuario WHERE correo = ?", (correo,)):
        raise ReglaNegocioError("Ya existe un usuario con ese correo.")
    id_usuario = bd.insertar("INSERT INTO usuario (correo, nombres, apellidos, password_hash, activo, creado_en) "
                             "VALUES (?, ?, ?, '!sin-clave', 1, ?)",
                             (correo, nombres.strip(), apellidos.strip(), a_texto_fecha(ahora)), "id_usuario")
    bd.ejecutar("INSERT INTO usuario_rol (id_usuario, id_rol) SELECT CAST(? AS INTEGER), id_rol FROM rol WHERE nombre = ?", (id_usuario, rol))
    token = crear_token(bd, id_usuario, ahora, minutos=48 * 60)
    auditar(bd, id_actor, "CREAR_USUARIO", "usuario", id_usuario, f"rol {rol}", ahora, ip)
    return id_usuario, token


def cambiar_estado_usuario(bd, id_actor, id_usuario, activo, ahora, ip="n/a"):
    exigir(bd, id_actor, "USUARIO_GESTIONAR", ahora, ip, "usuario", id_usuario)
    if not bd.uno("SELECT 1 AS x FROM usuario WHERE id_usuario = ?", (id_usuario,)):
        raise ReglaNegocioError("El usuario no existe.")
    if not activo:
        if id_actor == id_usuario:
            raise ReglaNegocioError("No puedes desactivar tu propia cuenta.")
        if rol_de(bd, id_usuario) == "DUENA" and _duenas_activas(bd) <= 1:
            raise ReglaNegocioError("Debe quedar al menos una duena activa.")
    bd.ejecutar("UPDATE usuario SET activo = ? WHERE id_usuario = ?", (1 if activo else 0, id_usuario))
    auditar(bd, id_actor, "ACTIVAR_USUARIO" if activo else "DESACTIVAR_USUARIO", "usuario", id_usuario, "", ahora, ip)


def cambiar_rol_usuario(bd, id_actor, id_usuario, rol, ahora, ip="n/a"):
    exigir(bd, id_actor, "USUARIO_GESTIONAR", ahora, ip, "usuario", id_usuario)
    if rol not in ROLES_VALIDOS:
        raise ReglaNegocioError("El rol indicado no existe.")
    actual = rol_de(bd, id_usuario)
    if actual is None:
        raise ReglaNegocioError("El usuario no existe.")
    if actual == "DUENA" and rol != "DUENA" and _duenas_activas(bd) <= 1:
        raise ReglaNegocioError("Debe quedar al menos una duena activa.")
    bd.ejecutar("DELETE FROM usuario_rol WHERE id_usuario = ?", (id_usuario,))
    bd.ejecutar("INSERT INTO usuario_rol (id_usuario, id_rol) SELECT CAST(? AS INTEGER), id_rol FROM rol WHERE nombre = ?", (id_usuario, rol))
    auditar(bd, id_actor, "CAMBIAR_ROL", "usuario", id_usuario, f"{actual}->{rol}", ahora, ip)


# ---------- auditoria y bitacora ----------
def ultimos_auditoria(bd, limite=100):
    return bd.todos("SELECT a.id_auditoria, a.fecha, COALESCE(u.correo, '-') AS usuario, a.accion, a.entidad, "
                    "a.id_entidad, a.detalle, a.ip_origen FROM auditoria a LEFT JOIN usuario u ON u.id_usuario = a.id_usuario "
                    "ORDER BY a.id_auditoria DESC LIMIT ?", (limite,))


def guardar_eventos(bd, eventos):
    for e in eventos:
        bd.ejecutar("INSERT INTO evento_integracion (id_modulo, metodo, ruta, resultado, http_status, duracion_ms, detalle, fecha) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                    (e["id_modulo"], e["metodo"], e["ruta"][:80], e["resultado"], e.get("http_status"), e["ms"],
                     json.dumps(e.get("detalle") or {}), a_texto_fecha(e["fecha"])))


def ultimos_eventos(bd, limite=20):
    return bd.todos("SELECT e.fecha, m.nombre AS modulo, e.metodo, e.ruta, e.resultado, e.duracion_ms "
                    "FROM evento_integracion e JOIN modulo_externo m ON m.id_modulo = e.id_modulo "
                    "ORDER BY e.id_evento DESC LIMIT ?", (limite,))
