"""Sitio publico: inicio, catalogo con stock, carrito y pago, pedido confirmado y reserva de hora (enlace a citas)."""
import json
import os
import re
import secrets
from datetime import date, timedelta

from flask import Blueprint, abort, current_app, flash, redirect, render_template, request, send_from_directory, session, url_for

from . import servicios
from .db import a_texto_fecha
from .gateway import (ClienteModulo, ErrorCliente, ModuloNoDisponible, agregar, estado_stock, preparar_items)
from .reglas import (ReglaNegocioError, validar_cantidad, validar_correo, validar_nombre, validar_rut,
                     validar_telefono_cl)

bp = Blueprint("publico", __name__)

# Servicios de peluqueria que se pueden consultar en el modulo de citas (el identificador es el que entiende ese modulo).
DETALLE_SERVICIOS = {
    "1": {"nombre": "Corte y peinado", "texto": "Corte, secado y peinado a tu medida, con asesoría para tu tipo de cabello.", "imagen": "corte"},
    "2": {"nombre": "Coloración", "texto": "Tintes, mechas y matices con productos profesionales para cuidar tu fibra capilar.", "imagen": "color"},
    "3": {"nombre": "Tratamiento capilar", "texto": "Hidratación y reparación para devolverle brillo y suavidad a tu cabello.", "imagen": "tratamiento"},
}
SERVICIOS = {k: v["nombre"] for k, v in DETALLE_SERVICIOS.items()}
CATEGORIAS = {"productos": "Productos", "profesionales": "Para profesionales", "accesorios": "Accesorios"}


# ---------- apoyo: clientes de modulos y bitacora ----------
def clientes_modulos():
    app = current_app
    filas = app.get_bd().todos("SELECT id_modulo, nombre, base_url, timeout_ms FROM modulo_externo")
    return {f["nombre"]: ClienteModulo(f, app.config["SECRETO_MODULOS"], reloj=app.ahora) for f in filas}


def volcar(clientes):
    """Guarda en la bitacora de integracion lo ocurrido en las llamadas de esta solicitud."""
    eventos = [e for c in clientes.values() for e in c.bitacora]
    if eventos:
        servicios.guardar_eventos(current_app.get_bd(), eventos)
    for c in clientes.values():
        c.bitacora.clear()


def catalogo_fusionado(clientes):
    """Ventas entrega precio y descripcion; inventario entrega el stock. Devuelve (productos, ventas_ok, inventario_ok)."""
    res = agregar({"ventas": lambda: clientes["ventas"].llamar("GET", "/productos"),
                   "inventario": lambda: clientes["inventario"].llamar("GET", "/stock")})
    volcar(clientes)
    if res["ventas"]["estado"] != "OK":
        return [], False, res["inventario"]["estado"] == "OK"
    stock = {}
    if res["inventario"]["estado"] == "OK":
        stock = {s["id"]: s["disponible"] for s in res["inventario"]["datos"]["stock"]}
    productos = []
    for p in res["ventas"]["datos"]["items"]:
        disp = stock.get(p["id"], p["stock"] if res["inventario"]["estado"] == "OK" else None)
        antes = p.get("precio_antes")
        productos.append({**p, "disponible": disp, "estado_stock": estado_stock(disp),
                          # campos opcionales del contrato: si faltan o vienen mal, el producto se muestra igual sin ellos
                          "marca": p["marca"] if isinstance(p.get("marca"), str) else "",
                          "categoria": p["categoria"] if p.get("categoria") in CATEGORIAS else "productos",
                          "precio_antes": antes if isinstance(antes, int) and not isinstance(antes, bool) and antes > p["precio"] else None})
    return productos, True, res["inventario"]["estado"] == "OK"


# ---------- inicio y paginas editables ----------
@bp.get("/")
def inicio():
    pagina = servicios.pagina_publica(current_app.get_bd(), "inicio")
    clientes = clientes_modulos()
    productos, ventas_ok, _ = catalogo_fusionado(clientes)       # si ventas falla, la portada sigue sin la seccion de destacados
    disponibles = [p for p in productos if p["estado_stock"] != "AGOTADO"] if ventas_ok else []
    destacados = sorted(disponibles, key=lambda p: p["precio_antes"] is None)[:3]        # primero los que estan en oferta
    return render_template("inicio.html", pagina=pagina, destacados=destacados, categorias=CATEGORIAS, servicios=DETALLE_SERVICIOS)


@bp.get("/p/<slug>")
def pagina(slug):
    p = servicios.pagina_publica(current_app.get_bd(), slug)
    if not p:
        abort(404)
    return render_template("pagina.html", pagina=p)


# ---------- catalogo ----------
@bp.get("/servicios")
def lista_servicios():
    return render_template("servicios.html", pagina=servicios.pagina_publica(current_app.get_bd(), "servicios"), servicios=DETALLE_SERVICIOS)


@bp.get("/catalogo")
def catalogo():
    clientes = clientes_modulos()
    productos, ventas_ok, inv_ok = catalogo_fusionado(clientes)
    cat = request.args.get("cat", "")
    if cat in CATEGORIAS:
        productos = [p for p in productos if p["categoria"] == cat]
    else:
        cat = ""                                                    # categoria desconocida: se muestra todo
    return render_template("catalogo.html", productos=productos, ventas_ok=ventas_ok, inv_ok=inv_ok, categorias=CATEGORIAS, cat=cat)


# Fotos subidas desde el panel: solo se sirven archivos con nombre <id>.<jpg|png|webp>, nunca rutas arbitrarias.
@bp.get("/fotos/<nombre>")
def foto_subida(nombre):
    if not re.fullmatch(r"\d{1,6}\.(jpg|png|webp)", nombre):
        abort(404)
    return send_from_directory(os.path.abspath(current_app.config["FOTOS_DIR"]), nombre, max_age=0)


# ---------- carrito ----------
def _carrito():
    return session.setdefault("carrito", {})


@bp.post("/carrito/agregar")
def carrito_agregar():
    try:
        id_p = str(int(request.form.get("id", "")))
        cant = validar_cantidad(request.form.get("cantidad", "1"))
    except (ValueError, ReglaNegocioError) as e:
        flash(str(e) if isinstance(e, ReglaNegocioError) else "Producto invalido.", "error")
        return redirect(url_for("publico.catalogo"))
    clientes = clientes_modulos()
    productos, ventas_ok, _ = catalogo_fusionado(clientes)
    if not ventas_ok:
        flash("No pudimos agregar el producto porque el catalogo no esta disponible por ahora. Intenta en unos minutos.", "aviso")
        return redirect(url_for("publico.catalogo"))
    prod = next((p for p in productos if str(p["id"]) == id_p), None)
    if not prod:
        flash("Ese producto no existe.", "error")
        return redirect(url_for("publico.catalogo"))
    if prod["estado_stock"] == "AGOTADO":
        flash(f"{prod['nombre']} esta agotado por ahora.", "error")
        return redirect(url_for("publico.catalogo"))
    carrito = _carrito()
    if not carrito:
        session["idem"] = secrets.token_hex(16)        # clave nueva para cada compra
    nueva = carrito.get(id_p, {"cant": 0, "nombre": prod["nombre"]})["cant"] + cant
    if nueva > 10 or (prod["disponible"] is not None and nueva > prod["disponible"]):
        tope = 10 if prod["disponible"] is None else min(10, prod["disponible"])
        flash(f"Solo puedes llevar hasta {tope} unidades de {prod['nombre']}.", "error")
        return redirect(url_for("publico.catalogo"))
    carrito[id_p] = {"cant": nueva, "nombre": prod["nombre"]}
    session.modified = True
    flash(f"Agregamos {prod['nombre']} a tu carrito.", "exito")
    return redirect(url_for("publico.carrito"))


@bp.post("/carrito/quitar")
def carrito_quitar():
    _carrito().pop(str(request.form.get("id", "")), None)
    session.modified = True
    flash("Quitamos el producto de tu carrito.", "info")
    return redirect(url_for("publico.carrito"))


def _vista_carrito(errores=None, datos=None, status=200):
    carrito = _carrito()
    precios, precios_ok = {}, True
    if carrito:
        clientes = clientes_modulos()
        productos, precios_ok, _ = catalogo_fusionado(clientes)
        precios = {str(p["id"]): p["precio"] for p in productos}
    filas = [{"id": k, "nombre": v["nombre"], "cant": v["cant"], "precio": precios.get(k)} for k, v in carrito.items()]
    estimado = sum(f["precio"] * f["cant"] for f in filas if f["precio"] is not None) if precios_ok else None
    return render_template("carrito.html", filas=filas, estimado=estimado, precios_ok=precios_ok,
                           errores=errores or {}, datos=datos or {}), status


@bp.get("/carrito")
def carrito():
    return _vista_carrito()


@bp.post("/carrito/pagar")
def carrito_pagar():
    bd = current_app.get_bd()
    clave = session.get("idem")
    if clave:                                            # doble clic o reintento: se devuelve el mismo pedido
        previo = bd.uno("SELECT id_pedido FROM solicitud_idempotente WHERE clave = ?", (clave,))
        if previo:
            return redirect(url_for("publico.pedido", id_pedido=previo["id_pedido"]))
    if not _carrito() or not clave:
        flash("Tu carrito esta vacio.", "aviso")
        return redirect(url_for("publico.carrito"))
    datos = {k: (request.form.get(k) or "").strip() for k in ("nombre", "rut", "correo", "telefono")}
    errores = {}
    if not validar_nombre(datos["nombre"], 3, 80):
        errores["nombre"] = "Escribe tu nombre completo (entre 3 y 80 letras)."
    if not validar_rut(datos["rut"]):
        errores["rut"] = "El RUT no es valido. Revisa el digito verificador, por ejemplo 12.345.678-5."
    if not validar_correo(datos["correo"]):
        errores["correo"] = "Escribe un correo valido, por ejemplo nombre@correo.cl."
    if not validar_telefono_cl(datos["telefono"]):
        errores["telefono"] = "Escribe un celular chileno de 9 digitos que empiece con 9."
    if errores:
        flash("Revisa los campos marcados para poder continuar.", "error")
        return _vista_carrito(errores, datos, 422)
    try:
        items = preparar_items([{"id": k, "cantidad": v["cant"]} for k, v in _carrito().items()])
    except ReglaNegocioError as e:
        flash(str(e), "error")
        return redirect(url_for("publico.carrito"))
    clientes = clientes_modulos()
    try:
        resp = clientes["ventas"].llamar("POST", "/pedidos", usuario="cliente-web", rol="CLIENTE", idem=clave,
                                         cuerpo={"items": items, "cliente": {"nombre": datos["nombre"], "correo": datos["correo"],
                                                                              "telefono": datos["telefono"]}})
    except ErrorCliente as e:
        volcar(clientes)
        msg = (e.cuerpo or {}).get("error", "") if e.status == 409 else ""
        flash(f"No pudimos completar la compra: {msg}. Ajusta tu carrito." if msg else
              "No pudimos completar la compra con esos datos. Revisa tu carrito.", "error")
        return redirect(url_for("publico.carrito"))
    except ModuloNoDisponible:
        volcar(clientes)
        flash("No pudimos iniciar la compra; tu carrito se mantiene. Intenta de nuevo en unos minutos.", "aviso")
        return redirect(url_for("publico.carrito"))
    volcar(clientes)
    try:
        bd.ejecutar("INSERT INTO solicitud_idempotente (clave, id_pedido, respuesta, creada_en) VALUES (?, ?, ?, ?)",
                    (clave, resp["id_pedido"], json.dumps(resp), a_texto_fecha(current_app.ahora())))
        bd.commit()
    except bd.IntegrityError:                           # otra solicitud identica llego antes: no pasa nada
        bd.rollback()
    session["pedidos"] = (session.get("pedidos", []) + [resp["id_pedido"]])[-20:]
    session["carrito"] = {}
    return redirect(url_for("publico.pedido", id_pedido=resp["id_pedido"]))


@bp.get("/pedido/<int:id_pedido>")
def pedido(id_pedido):
    if id_pedido not in session.get("pedidos", []):     # solo quien hizo el pedido puede verlo
        abort(404)
    bd = current_app.get_bd()
    guardado = bd.uno("SELECT respuesta FROM solicitud_idempotente WHERE id_pedido = ?", (id_pedido,))
    resp = json.loads(guardado["respuesta"]) if guardado and isinstance(guardado["respuesta"], str) else \
        (guardado["respuesta"] if guardado else {})
    clientes = clientes_modulos()
    try:
        estado = clientes["ventas"].llamar("GET", f"/pedidos/{id_pedido}", usuario="cliente-web", rol="CLIENTE")["estado"]
    except (ModuloNoDisponible, ErrorCliente):
        estado = None                                   # la pagina avisa que el estado se esta actualizando
    volcar(clientes)
    return render_template("pedido.html", id_pedido=id_pedido, total=resp.get("total"), url_pago=resp.get("url_pago"), estado=estado)


# ---------- reservar hora (solo enlace al modulo de citas) ----------
@bp.get("/reservar")
def reservar():
    servicio, fecha = request.args.get("servicio", ""), request.args.get("fecha", "")
    horarios, aviso, error = None, None, None
    hoy = current_app.ahora().date()
    if servicio and fecha:
        if servicio not in SERVICIOS:
            error = "Elige uno de los servicios de la lista."
        else:
            try:
                f = date.fromisoformat(fecha)
                if not hoy <= f <= hoy + timedelta(days=60):
                    error = "Elige una fecha entre hoy y los proximos 60 dias."
            except ValueError:
                error = "Escribe la fecha con formato valido."
        if not error:
            clientes = clientes_modulos()
            res = agregar({"citas": lambda: clientes["citas"].llamar("GET", "/disponibilidad", {"servicio": servicio, "fecha": fecha})})
            volcar(clientes)
            if res["citas"]["estado"] == "OK":
                horarios = res["citas"]["datos"]["horarios"]
            else:
                aviso = "Reservar hora no esta disponible por ahora."
    return render_template("reservar.html", servicios=SERVICIOS, detalle=DETALLE_SERVICIOS.get(servicio), servicio=servicio, fecha=fecha or (hoy + timedelta(days=1)).isoformat(),
                           minimo=hoy.isoformat(), maximo=(hoy + timedelta(days=60)).isoformat(), horarios=horarios, aviso=aviso, error=error)
