"""Fabrica de la aplicacion: configuracion, base de datos por solicitud, CSRF, cabeceras de seguridad y errores."""
import logging
import os

from flask import Flask, g, render_template, request, session

from . import seguridad, servicios
from .config import cargar_config
from .db import BD
from .gateway import ahora_utc
from .reglas import sanitizar_html

log = logging.getLogger("rgbeauty")

FOTO_MAX_BYTES = 2 * 1024 * 1024         # foto de producto subida desde el panel

CSP = ("default-src 'self'; img-src 'self' data:; style-src 'self'; script-src 'self'; "
       "form-action 'self'; frame-ancestors 'none'; base-uri 'self'; object-src 'none'")


def create_app(sobrescribir=None):
    cfg = cargar_config(sobrescribir)
    app = Flask(__name__)
    app.config.update(cfg)
    app.secret_key = cfg["SECRET_KEY"]
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")

    if cfg.get("AUTO_ESQUEMA", True):
        bd = BD(cfg["DATABASE_URL"])
        bd.crear_esquema()
        bd.cerrar()

    # ---------- utilidades disponibles en rutas y plantillas ----------
    def ahora():
        reloj = app.config.get("RELOJ")
        return reloj() if reloj else ahora_utc()

    app.ahora = ahora

    def get_bd():
        if "bd" not in g:
            g.bd = BD(app.config["DATABASE_URL"])
        return g.bd

    app.get_bd = get_bd

    @app.teardown_request
    def cerrar_bd(exc):
        bd = g.pop("bd", None)
        if bd is not None:
            if exc is None:
                bd.commit()
            else:
                bd.rollback()
            bd.cerrar()

    # ---------- tamano maximo: 64 KB en general; solo la subida de fotos admite hasta 2 MB (+ margen del formulario) ----------
    @app.before_request
    def limite_de_tamano():
        if request.endpoint == "admin.producto_foto":
            request.max_content_length = FOTO_MAX_BYTES + 64 * 1024

    # ---------- sesion de administracion: el usuario se vuelve a leer en cada solicitud ----------
    @app.before_request
    def cargar_usuario():
        g.usuario, g.permisos, g.rol = None, set(), None
        uid = session.get("uid")
        if uid:
            bd = get_bd()
            u = bd.uno("SELECT id_usuario, correo, nombres, apellidos FROM usuario WHERE id_usuario = ? AND activo = 1", (uid,))
            if u:
                g.usuario, g.permisos, g.rol = u, servicios.permisos_de(bd, uid), servicios.rol_de(bd, uid)
            else:
                session.pop("uid", None)         # cuenta desactivada: la sesion deja de servir

    # ---------- CSRF en toda operacion que cambia datos ----------
    @app.before_request
    def verificar_csrf():
        if request.method in ("POST", "PUT", "PATCH", "DELETE"):
            if not seguridad.csrf_valido(session.get("csrf"), request.form.get("csrf_token")):
                log.warning("CSRF rechazado en %s desde %s", request.path, request.remote_addr)
                return render_template("error.html", codigo=400, titulo="No pudimos validar tu solicitud",
                                       texto="La pagina estuvo abierta mucho tiempo o la solicitud no vino de nuestro sitio. "
                                             "Vuelve atras, recarga la pagina e intenta de nuevo."), 400

    @app.after_request
    def cabeceras(resp):
        resp.headers["Content-Security-Policy"] = CSP
        resp.headers["X-Content-Type-Options"] = "nosniff"
        resp.headers["X-Frame-Options"] = "DENY"
        resp.headers["Referrer-Policy"] = "same-origin"
        resp.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
        if app.config["ENTORNO"] == "produccion":
            resp.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
        if request.path.startswith("/admin"):
            resp.headers["Cache-Control"] = "no-store"
        return resp

    @app.context_processor
    def contexto():
        if "csrf" not in session:
            session["csrf"] = seguridad.nuevo_csrf()
        return {"csrf_token": session["csrf"], "usuario": g.get("usuario"), "rol": g.get("rol"),
                "puede": lambda codigo: codigo in g.get("permisos", set()),
                "n_carrito": sum(v["cant"] for v in session.get("carrito", {}).values()),
                "whatsapp": app.config["WHATSAPP"],
                "negocio": {"whatsapp": app.config["WHATSAPP"], "wa_link": "https://wa.me/" + "".join(c for c in app.config["WHATSAPP"] if c.isdigit()),
                            "instagram": app.config["INSTAGRAM"], "instagram_usuario": app.config["INSTAGRAM_USUARIO"],
                            "horario": app.config["HORARIO"], "duena": app.config["DUENA_NOMBRE"]}}

    def imagen_producto(id_producto):
        """Prioridad: foto subida desde el panel (data/fotos) > foto o ilustracion del proyecto (static/img/productos) > generica."""
        from flask import url_for
        for ext in ("jpg", "png", "webp"):
            ruta = os.path.join(app.config["FOTOS_DIR"], f"{id_producto}.{ext}")
            if os.path.exists(ruta):
                return url_for("publico.foto_subida", nombre=f"{id_producto}.{ext}", v=int(os.path.getmtime(ruta)))
        carpeta = os.path.join(app.static_folder, "img", "productos")
        for ext in ("jpg", "jpeg", "png", "webp", "svg"):
            if os.path.exists(os.path.join(carpeta, f"{id_producto}.{ext}")):
                return url_for("static", filename=f"img/productos/{id_producto}.{ext}")
        return url_for("static", filename="img/productos/generico.svg")

    app.jinja_env.globals["imagen_producto"] = imagen_producto

    @app.template_filter("clp")
    def clp(v):
        return "$" + f"{int(v):,}".replace(",", ".")

    @app.template_filter("limpio")
    def limpio(html_texto):
        return sanitizar_html(html_texto)      # segunda barrera al mostrar contenido editable

    @app.template_filter("fecha")
    def fecha(v):
        from .db import a_datetime
        d = a_datetime(v)
        return d.strftime("%d-%m-%Y %H:%M") if d else "-"

    # ---------- errores: mensaje amable, sin datos tecnicos ----------
    def pagina_error(codigo, titulo, texto):
        return render_template("error.html", codigo=codigo, titulo=titulo, texto=texto), codigo

    @app.errorhandler(403)
    def e403(_):
        return pagina_error(403, "No tienes permiso para esto", "Tu perfil no incluye esta accion. Si la necesitas, pidela a la duena.")

    @app.errorhandler(404)
    def e404(_):
        return pagina_error(404, "No encontramos esa pagina", "Revisa la direccion o vuelve al inicio.")

    @app.errorhandler(405)
    def e405(_):
        return pagina_error(405, "Accion no permitida", "Esa direccion no admite la accion solicitada.")

    @app.errorhandler(413)
    def e413(_):
        return pagina_error(413, "El envio es demasiado grande", "Reduce el texto e intenta de nuevo.")

    @app.errorhandler(500)
    def e500(e):
        log.exception("Error interno en %s", request.path)
        return pagina_error(500, "Algo salio mal de nuestro lado", "Ya quedo registrado. Intenta de nuevo en unos minutos.")

    from .rutas_admin import bp as admin_bp
    from .rutas_publico import bp as publico_bp
    app.register_blueprint(publico_bp)
    app.register_blueprint(admin_bp, url_prefix="/admin")
    return app
