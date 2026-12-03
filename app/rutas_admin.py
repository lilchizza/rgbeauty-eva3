"""Panel de administracion: ingreso, contenido, productos, usuarios, auditoria y estado de los modulos."""
import logging
import os
from functools import wraps

from flask import Blueprint, current_app, flash, g, redirect, render_template, request, session, url_for

from . import seguridad, servicios
from .db import a_texto_fecha
from .gateway import ErrorCliente, ModuloNoDisponible, breaker_de
from .reglas import (PermisoDenegado, ReglaNegocioError, sanitizar_html, validar_correo, validar_nombre)
from .rutas_publico import catalogo_fusionado, clientes_modulos, volcar

FOTO_MAX_BYTES = 2 * 1024 * 1024


def tipo_de_imagen(datos):
    """Reconoce JPG, PNG y WEBP por su firma (los primeros bytes), sin confiar en el nombre ni en el tipo que declara el navegador."""
    if datos.startswith(b"\xff\xd8\xff"):
        return "jpg"
    if datos.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png"
    if datos[:4] == b"RIFF" and datos[8:12] == b"WEBP":
        return "webp"
    return None

bp = Blueprint("admin", __name__)
log = logging.getLogger("rgbeauty.admin")


def _ip():
    return request.remote_addr or "n/a"


def _bd():
    return current_app.get_bd()


def requiere_login(f):
    @wraps(f)
    def interior(*a, **k):
        if not g.usuario:
            return redirect(url_for("admin.ingresar"))
        return f(*a, **k)
    return interior


def requiere(codigo):
    """Exige sesion y el permiso indicado. Si falta, se responde 403 y el intento queda en la auditoria."""
    def deco(f):
        @wraps(f)
        @requiere_login
        def interior(*a, **k):
            try:
                servicios.exigir(_bd(), g.usuario["id_usuario"], codigo, current_app.ahora(), _ip(), request.endpoint or "ruta")
            except PermisoDenegado:
                return render_template("error.html", codigo=403, titulo="No tienes permiso para esto",
                                       texto="Tu perfil no incluye esta accion. Si la necesitas, pidela a la duena."), 403
            return f(*a, **k)
        return interior
    return deco


def _correo_simulado(asunto, destino, enlace):
    """SERVICIO EXTERNO SIMULADO: en vez de enviar un correo real, deja el mensaje en data/correos_simulados.log.
    En produccion aqui se llamaria al servicio de correo transaccional."""
    with open(current_app.config["CORREOS_LOG"], "a", encoding="utf-8") as f:
        f.write(f"{a_texto_fecha(current_app.ahora())} | para: {destino} | asunto: {asunto} | enlace: {enlace}\n")


# ---------- ingreso y salida ----------
@bp.route("/ingresar", methods=["GET", "POST"])
def ingresar():
    if g.usuario:
        return redirect(url_for("admin.panel"))
    if request.method == "POST":
        bd, ahora = _bd(), current_app.ahora()
        correo = (request.form.get("correo") or "").strip().lower()[:120]
        ok, motivo, uid = seguridad.intentar_login(bd, correo, request.form.get("clave") or "", ahora)
        if ok:
            csrf_viejo = session.get("csrf")
            session.clear()                              # nueva sesion al ingresar (evita fijacion de sesion)
            session["uid"], session["csrf"], session.permanent = uid, seguridad.nuevo_csrf(), True
            servicios.auditar(bd, uid, "LOGIN_OK", "usuario", uid, "", ahora, _ip())
            return redirect(url_for("admin.panel"))
        accion = "LOGIN_BLOQUEADO" if motivo == "BLOQUEADO" else "LOGIN_FALLIDO"
        servicios.auditar(bd, uid, accion, "usuario", uid, "Credenciales invalidas" if motivo != "BLOQUEADO" else "Cuenta bloqueada", ahora, _ip())
        bd.commit()
        msg = "Cuenta bloqueada temporalmente por intentos fallidos. Intenta de nuevo en 15 minutos." if motivo == "BLOQUEADO" \
            else "El correo o la contrasena no coinciden. Revisa los datos e intenta de nuevo."
        flash(msg, "error")
        return render_template("admin/ingresar.html", correo=correo), 401
    return render_template("admin/ingresar.html", correo="")


@bp.post("/salir")
def salir():
    session.clear()
    flash("Cerraste tu sesion.", "info")
    return redirect(url_for("admin.ingresar"))


@bp.get("/")
@requiere_login
def panel():
    bd = _bd()
    resumen = {"paginas": bd.todos("SELECT estado, COUNT(*) AS n FROM pagina GROUP BY estado"),
               "pendientes": bd.escalar("SELECT COUNT(*) FROM pagina WHERE estado = 'EN_REVISION'")}
    return render_template("admin/panel.html", resumen=resumen)


# ---------- recuperacion e invitacion ----------
@bp.route("/recuperar", methods=["GET", "POST"])
def recuperar():
    mensaje = None
    if request.method == "POST":
        bd, ahora = _bd(), current_app.ahora()
        correo = (request.form.get("correo") or "").strip().lower()[:120]
        mensaje, token = seguridad.solicitar_recuperacion(bd, correo, ahora) if validar_correo(correo) else (seguridad.MENSAJE_RECUPERACION, None)
        if token:
            _correo_simulado("Restablecer contrasena", correo, url_for("admin.restablecer", token=token, _external=True))
    return render_template("admin/recuperar.html", mensaje=mensaje)


@bp.route("/recuperar/<token>", methods=["GET", "POST"])
def restablecer(token):
    bd, ahora = _bd(), current_app.ahora()
    vigente = seguridad.token_vigente(bd, token, ahora)
    if not vigente:
        return render_template("admin/restablecer.html", valido=False, problemas=[]), 410
    problemas = []
    if request.method == "POST":
        clave, repetida = request.form.get("clave") or "", request.form.get("repetida") or ""
        if clave != repetida:
            problemas = ["Las dos contrasenas no coinciden."]
        else:
            ok, problemas = seguridad.usar_token(bd, token, clave, ahora)
            if ok:
                servicios.auditar(bd, vigente["id_usuario"], "CAMBIO_CLAVE", "usuario", vigente["id_usuario"], "", ahora, _ip())
                flash("Listo, tu contrasena quedo actualizada. Ya puedes ingresar.", "exito")
                return redirect(url_for("admin.ingresar"))
        return render_template("admin/restablecer.html", valido=True, problemas=problemas), 422
    return render_template("admin/restablecer.html", valido=True, problemas=problemas)


# ---------- contenido ----------
@bp.get("/paginas")
@requiere("CONTENIDO_EDITAR")
def paginas():
    return render_template("admin/paginas.html", paginas=servicios.listar_paginas(_bd()))


@bp.route("/paginas/nueva", methods=["GET", "POST"])
@requiere("CONTENIDO_EDITAR")
def pagina_nueva():
    if request.method == "POST":
        try:
            id_p = servicios.crear_pagina(_bd(), g.usuario["id_usuario"], request.form.get("titulo"), request.form.get("texto"), current_app.ahora(), _ip())
        except ReglaNegocioError as e:
            _bd().rollback()                             # no debe quedar una pagina a medias
            flash(str(e), "error")
            return render_template("admin/pagina_form.html", pagina=None, titulo=request.form.get("titulo", ""), texto=request.form.get("texto", "")), 422
        flash("Creamos la pagina como borrador.", "exito")
        return redirect(url_for("admin.pagina_editar", id_pagina=id_p))
    return render_template("admin/pagina_form.html", pagina=None, titulo="", texto="")


@bp.route("/paginas/<int:id_pagina>", methods=["GET", "POST"])
@requiere("CONTENIDO_EDITAR")
def pagina_editar(id_pagina):
    bd = _bd()
    pagina = servicios.obtener_pagina(bd, id_pagina)
    if not pagina:
        return render_template("error.html", codigo=404, titulo="No encontramos esa pagina", texto="Vuelve al listado de paginas."), 404
    if request.method == "POST":
        try:
            servicios.editar_pagina(bd, g.usuario["id_usuario"], id_pagina, request.form.get("titulo"), request.form.get("texto"), current_app.ahora(), _ip())
            flash("Guardamos los cambios.", "exito")
            return redirect(url_for("admin.pagina_editar", id_pagina=id_pagina))
        except ReglaNegocioError as e:
            bd.rollback()
            flash(str(e), "error")
            return render_template("admin/pagina_form.html", pagina=pagina, titulo=request.form.get("titulo", ""), texto=request.form.get("texto", "")), 422
    return render_template("admin/pagina_form.html", pagina=pagina, titulo=pagina["titulo"], texto=servicios.texto_de_bloques(bd, id_pagina))


@bp.post("/paginas/<int:id_pagina>/estado")
@requiere_login
def pagina_estado(id_pagina):
    bd = _bd()
    try:
        servicios.cambiar_estado_pagina(bd, g.usuario["id_usuario"], id_pagina, request.form.get("nuevo", ""), current_app.ahora(), _ip())
        flash("Actualizamos el estado de la pagina.", "exito")
    except PermisoDenegado:
        return render_template("error.html", codigo=403, titulo="No tienes permiso para esto",
                               texto="Publicar o despublicar paginas lo hace solo la duena."), 403
    except ReglaNegocioError as e:
        flash(str(e), "error")
    return redirect(url_for("admin.paginas"))


# ---------- productos (los datos viven en el modulo de ventas) ----------
@bp.get("/productos")
@requiere("PRODUCTO_EDITAR")
def productos():
    clientes = clientes_modulos()
    lista, ventas_ok, _ = catalogo_fusionado(clientes)
    return render_template("admin/productos.html", productos=lista, ventas_ok=ventas_ok)


@bp.post("/productos/<int:id_producto>")
@requiere("PRODUCTO_EDITAR")
def producto_editar(id_producto):
    bd, ahora = _bd(), current_app.ahora()
    cuerpo = {}
    descripcion = sanitizar_html(request.form.get("descripcion", "")).strip()
    if "precio" in request.form and request.form["precio"].strip():
        try:
            servicios.exigir(bd, g.usuario["id_usuario"], "PRECIO_EDITAR", ahora, _ip(), "producto", id_producto)
        except PermisoDenegado:
            return render_template("error.html", codigo=403, titulo="No tienes permiso para cambiar precios",
                                   texto="Los precios los cambia solo la duena. Tu intento quedo registrado."), 403
        try:
            precio = int(request.form["precio"])
            if not 100 <= precio <= 1_000_000:
                raise ValueError
        except ValueError:
            flash("El precio debe ser un numero entero entre $100 y $1.000.000.", "error")
            return redirect(url_for("admin.productos"))
        cuerpo["precio"] = precio
    if descripcion:
        if len(descripcion) > 300:
            flash("La descripcion no puede superar los 300 caracteres.", "error")
            return redirect(url_for("admin.productos"))
        cuerpo["descripcion"] = descripcion
    if not cuerpo:
        flash("No hay cambios para guardar.", "aviso")
        return redirect(url_for("admin.productos"))
    clientes = clientes_modulos()
    try:
        clientes["ventas"].llamar("PATCH", f"/productos/{id_producto}", cuerpo=cuerpo, usuario=g.usuario["correo"], rol=g.rol)
    except (ModuloNoDisponible, ErrorCliente):
        volcar(clientes)
        flash("No pudimos guardar el cambio porque el modulo de ventas no responde. Tu cambio no se aplico; intenta de nuevo.", "aviso")
        return redirect(url_for("admin.productos"))
    volcar(clientes)
    servicios.auditar(bd, g.usuario["id_usuario"], "CAMBIO_PRECIO" if "precio" in cuerpo else "EDITAR_PRODUCTO", "producto", id_producto,
                      f"precio {cuerpo['precio']}" if "precio" in cuerpo else "descripcion", ahora, _ip())
    flash("Guardamos el cambio del producto.", "exito")
    return redirect(url_for("admin.productos"))


def _producto_existe(id_producto):
    """Devuelve True/False si el modulo de ventas conoce el producto, o None si ventas no responde."""
    clientes = clientes_modulos()
    lista, ventas_ok, _ = catalogo_fusionado(clientes)
    if not ventas_ok:
        return None
    return any(p["id"] == id_producto for p in lista)


@bp.post("/productos/<int:id_producto>/foto")
@requiere("PRODUCTO_EDITAR")
def producto_foto(id_producto):
    """Sube la foto de un producto. Controles: permiso, CSRF, tamano, firma real del archivo y nombre generado por el servidor."""
    bd, ahora = _bd(), current_app.ahora()
    archivo = request.files.get("foto")
    if not archivo or not archivo.filename:
        flash("Elige una foto en formato JPG, PNG o WEBP antes de subirla.", "error")
        return redirect(url_for("admin.productos"))
    datos = archivo.read(FOTO_MAX_BYTES + 1)
    if len(datos) > FOTO_MAX_BYTES:
        flash("La foto pesa más de 2 MB. Redúcela e inténtalo de nuevo.", "error")
        return redirect(url_for("admin.productos"))
    ext = tipo_de_imagen(datos)
    if not ext:
        servicios.auditar(bd, g.usuario["id_usuario"], "FOTO_RECHAZADA", "producto", id_producto, "formato no permitido", ahora, _ip())
        flash("Ese archivo no es una imagen válida. Usa una foto JPG, PNG o WEBP.", "error")
        return redirect(url_for("admin.productos"))
    existe = _producto_existe(id_producto)
    if existe is None:
        flash("No pudimos confirmar el producto porque el módulo de ventas no responde. Intenta de nuevo en unos minutos.", "aviso")
        return redirect(url_for("admin.productos"))
    if not existe:
        flash("Ese producto no existe.", "error")
        return redirect(url_for("admin.productos"))
    carpeta = os.path.abspath(current_app.config["FOTOS_DIR"])
    os.makedirs(carpeta, exist_ok=True)
    temporal = os.path.join(carpeta, f".{id_producto}.tmp")
    with open(temporal, "wb") as f:
        f.write(datos)
    for otra in ("jpg", "png", "webp"):                       # una sola foto por producto
        if otra != ext and os.path.exists(os.path.join(carpeta, f"{id_producto}.{otra}")):
            os.remove(os.path.join(carpeta, f"{id_producto}.{otra}"))
    os.replace(temporal, os.path.join(carpeta, f"{id_producto}.{ext}"))
    servicios.auditar(bd, g.usuario["id_usuario"], "SUBIR_FOTO", "producto", id_producto, f"{ext}, {len(datos)} bytes", ahora, _ip())
    flash("Guardamos la foto del producto.", "exito")
    return redirect(url_for("admin.productos"))


@bp.post("/productos/<int:id_producto>/foto/quitar")
@requiere("PRODUCTO_EDITAR")
def producto_foto_quitar(id_producto):
    quitada = False
    for ext in ("jpg", "png", "webp"):
        ruta = os.path.join(os.path.abspath(current_app.config["FOTOS_DIR"]), f"{id_producto}.{ext}")
        if os.path.exists(ruta):
            os.remove(ruta)
            quitada = True
    if quitada:
        servicios.auditar(_bd(), g.usuario["id_usuario"], "QUITAR_FOTO", "producto", id_producto, "", current_app.ahora(), _ip())
        flash("Quitamos la foto subida; el producto vuelve a su imagen original.", "info")
    else:
        flash("Ese producto no tiene una foto subida.", "aviso")
    return redirect(url_for("admin.productos"))


# ---------- usuarios ----------
@bp.get("/usuarios")
@requiere("USUARIO_GESTIONAR")
def usuarios():
    return render_template("admin/usuarios.html", usuarios=servicios.listar_usuarios(_bd()))


@bp.post("/usuarios/nuevo")
@requiere("USUARIO_GESTIONAR")
def usuario_nuevo():
    f = request.form
    try:
        _, token = servicios.crear_usuario(_bd(), g.usuario["id_usuario"], f.get("correo"), f.get("nombres", ""), f.get("apellidos", ""),
                                           f.get("rol", ""), current_app.ahora(), _ip())
        _correo_simulado("Invitacion a RG Beauty Spa", f["correo"].strip().lower(), url_for("admin.restablecer", token=token, _external=True))
        flash("Creamos la cuenta. La persona recibira un enlace para elegir su contrasena (vigente 48 horas).", "exito")
    except ReglaNegocioError as e:
        flash(str(e), "error")
    return redirect(url_for("admin.usuarios"))


@bp.post("/usuarios/<int:id_usuario>/estado")
@requiere("USUARIO_GESTIONAR")
def usuario_estado(id_usuario):
    try:
        servicios.cambiar_estado_usuario(_bd(), g.usuario["id_usuario"], id_usuario, request.form.get("activo") == "1", current_app.ahora(), _ip())
        flash("Actualizamos la cuenta.", "exito")
    except ReglaNegocioError as e:
        flash(str(e), "error")
    return redirect(url_for("admin.usuarios"))


@bp.post("/usuarios/<int:id_usuario>/rol")
@requiere("USUARIO_GESTIONAR")
def usuario_rol(id_usuario):
    try:
        servicios.cambiar_rol_usuario(_bd(), g.usuario["id_usuario"], id_usuario, request.form.get("rol", ""), current_app.ahora(), _ip())
        flash("Cambiamos el rol.", "exito")
    except ReglaNegocioError as e:
        flash(str(e), "error")
    return redirect(url_for("admin.usuarios"))


# ---------- auditoria y modulos ----------
@bp.get("/auditoria")
@requiere("AUDITORIA_VER")
def auditoria():
    return render_template("admin/auditoria.html", filas=servicios.ultimos_auditoria(_bd()))


@bp.get("/modulos")
@requiere("AUDITORIA_VER")
def modulos():
    bd = _bd()
    filas = bd.todos("SELECT nombre, base_url, version_contrato, timeout_ms, estado, ultima_verificacion FROM modulo_externo ORDER BY id_modulo")
    for f in filas:
        f["circuito"] = breaker_de(f["nombre"]).estado
    return render_template("admin/modulos.html", modulos=filas, eventos=servicios.ultimos_eventos(bd))


@bp.post("/modulos/verificar")
@requiere("AUDITORIA_VER")
def modulos_verificar():
    bd, ahora = _bd(), current_app.ahora()
    clientes = clientes_modulos()
    for nombre, c in clientes.items():
        try:
            c.llamar("GET", "/salud", usuario=g.usuario["correo"], rol=g.rol)
            lento = c.bitacora and c.bitacora[-1]["ms"] > c.timeout * 500          # mas de la mitad del timeout
            estado = "DEGRADADO" if lento else "ACTIVO"
        except (ModuloNoDisponible, ErrorCliente):
            estado = "INACTIVO"
        bd.ejecutar("UPDATE modulo_externo SET estado = ?, ultima_verificacion = ? WHERE nombre = ?", (estado, a_texto_fecha(ahora), nombre))
    volcar(clientes)
    servicios.auditar(bd, g.usuario["id_usuario"], "VERIFICAR_MODULOS", "modulo_externo", None, "", ahora, _ip())
    flash("Verificamos la conexion con los modulos.", "info")
    return redirect(url_for("admin.modulos"))
