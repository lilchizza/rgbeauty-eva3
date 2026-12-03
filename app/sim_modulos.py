"""MODULOS SIMULADOS de citas, ventas e inventario.

Representan a los modulos que desarrollan otros equipos. Hablan HTTP de verdad (otro puerto), validan el token
firmado del gateway y permiten forzar fallos para probar timeout, reintento, circuit breaker y contrato.
En produccion este archivo no se usa: el gateway apunta a las URL reales registradas en modulo_externo.
"""
import threading
import time
from datetime import datetime, timezone

from flask import Flask, jsonify, request

from .seguridad import TokenInvalido, verificar_token_servicio

# (id, nombre, descripcion, precio, stock, marca, categoria, precio_antes). Datos de demostracion; los tres primeros
# corresponden a productos reales del catalogo de RG Beauty. marca, categoria y precio_antes son campos opcionales
# del contrato: el sitio funciona igual si el modulo de ventas real no los entrega.
PRODUCTOS = [
    (1, "Set Edición Limitada Good To Glow Duo Light 100 ml", "Aceite de tratamiento y aceite corporal en edición limitada.", 49990, 8, "MOROCCANOIL", "productos", 52990),
    (2, "Voluminizador de Raíces 250 ml", "Spray que levanta la raíz y da cuerpo al cabello fino.", 30990, 3, "MOROCCANOIL", "productos", 32990),
    (3, "Máscara Clear 200 ml", "Máscara de tratamiento con pigmento transparente; aporta brillo.", 29990, 15, "MOROCCANOIL", "productos", 32990),
    (4, "Oxidante en crema 20 vol 900 ml", "Para coloración profesional en salón.", 8990, 0, "R&G SELECCIÓN", "profesionales", None),
    (5, "Spray Protector Térmico 200 ml", "Protege el cabello del calor de plancha y secador.", 14990, 5, "R&G SELECCIÓN", "productos", None),
    (6, "Cepillo Desenredante", "Desenreda sin tirar; apto para cabello húmedo.", 7990, 2, "R&G SELECCIÓN", "accesorios", None),
]
HORARIOS = [("10:00", "Romina"), ("11:00", "Francisca"), ("15:30", "Romina"), ("17:00", "Francisca")]


class Estado:
    def __init__(self):
        self.reiniciar()

    def reiniciar(self):
        self.lock = threading.Lock()
        self.productos = {i: {"id": i, "nombre": n, "descripcion": d, "precio": p, "stock": s, "marca": m, "categoria": c, "precio_antes": a}
                          for i, n, d, p, s, m, c, a in PRODUCTOS}
        self.pedidos, self.por_clave = {}, {}
        self.modos = {"ventas": "ok", "citas": "ok", "inventario": "ok"}
        self.llamadas = {"ventas": 0, "citas": 0, "inventario": 0}
        self.tokens_vistos = []
        self.latencias = {"ventas": 0.0, "citas": 0.0, "inventario": 0.0}


def crear_app_sim(secreto, lento_s=2.0):
    app = Flask("sim_modulos")
    est = Estado()
    app.estado = est

    def entrada(modulo):
        """Comun a todos los endpoints: cuenta la llamada, aplica el modo de falla y valida la identidad."""
        est.llamadas[modulo] += 1
        if est.latencias[modulo]:
            time.sleep(est.latencias[modulo])
        modo = est.modos[modulo]
        if modo == "lento":
            time.sleep(lento_s)
        if modo == "500":
            return jsonify(error="interno"), 500
        try:
            ident = verificar_token_servicio(request.headers.get("X-Identidad", ""), secreto,
                                             datetime.now(timezone.utc).replace(tzinfo=None))
        except TokenInvalido:
            return jsonify(error="token invalido"), 401
        est.tokens_vistos.append(ident)
        request.ident = ident
        return None

    # ---------- control (solo para pruebas y demostracion) ----------
    @app.post("/_control/<modulo>/<modo>")
    def control(modulo, modo):
        if modulo not in est.modos or modo not in ("ok", "lento", "500", "contrato"):
            return jsonify(error="invalido"), 400
        est.modos[modulo] = modo
        return jsonify(modulo=modulo, modo=modo)

    @app.post("/_control/reiniciar")
    def reiniciar():
        est.reiniciar()
        return jsonify(ok=True)

    @app.get("/_control/estado")
    def estado():
        return jsonify(pedidos=len(est.pedidos), llamadas=est.llamadas, modos=est.modos,
                       stock={i: p["stock"] for i, p in est.productos.items()})

    # ---------- salud ----------
    @app.get("/<modulo>/api/v1/salud")
    def salud(modulo):
        if modulo not in est.modos:
            return jsonify(error="no existe"), 404
        r = entrada(modulo)
        return r or jsonify(estado="ok", modulo=modulo)

    # ---------- ventas ----------
    @app.get("/ventas/api/v1/productos")
    def productos():
        r = entrada("ventas")
        if r:
            return r
        if est.modos["ventas"] == "contrato":
            return jsonify(items=[{"id": "1", "nombre": "x"}])
        return jsonify(items=list(est.productos.values()), pagina=1)

    @app.patch("/ventas/api/v1/productos/<int:id_p>")
    def editar_producto(id_p):
        r = entrada("ventas")
        if r:
            return r
        p = est.productos.get(id_p)
        if not p:
            return jsonify(error="producto inexistente"), 404
        datos = request.get_json(silent=True) or {}
        if "precio" in datos:
            if request.ident["rol"] != "DUENA":          # el modulo tambien se protege: defensa en profundidad
                return jsonify(error="solo la duena puede cambiar precios"), 403
            if not isinstance(datos["precio"], int) or not 100 <= datos["precio"] <= 1_000_000:
                return jsonify(error="precio fuera de rango"), 422
            p["precio"] = datos["precio"]
        if "descripcion" in datos:
            p["descripcion"] = str(datos["descripcion"])[:300]
        return jsonify(id=p["id"], descripcion=p["descripcion"], precio=p["precio"])

    @app.post("/ventas/api/v1/pedidos")
    def crear_pedido():
        r = entrada("ventas")
        if r:
            return r
        clave = request.headers.get("Idempotency-Key", "")
        if not clave:
            return jsonify(error="falta Idempotency-Key"), 400
        datos = request.get_json(silent=True) or {}
        with est.lock:
            if clave in est.por_clave:                     # reintento o doble clic: mismo pedido, no uno nuevo
                return jsonify(est.por_clave[clave]), 200
            total, items = 0, datos.get("items") or []
            if not items:
                return jsonify(error="pedido sin items"), 422
            for it in items:
                p = est.productos.get(it.get("id"))
                if not p:
                    return jsonify(error="producto inexistente"), 422
                if it["cantidad"] > p["stock"]:
                    return jsonify(error=f"stock insuficiente de {p['nombre']}"), 409
                total += p["precio"] * it["cantidad"]
            for it in items:
                est.productos[it["id"]]["stock"] -= it["cantidad"]
            id_pedido = len(est.pedidos) + 1
            resp = {"id_pedido": id_pedido, "total": total, "url_pago": f"https://pago.rgbeauty.test/o/{id_pedido}"}
            est.pedidos[id_pedido] = {**resp, "estado": "pendiente", "cliente": datos.get("cliente"), "items": items}
            est.por_clave[clave] = resp
        return jsonify(resp), 201

    @app.get("/ventas/api/v1/pedidos/<int:id_pedido>")
    def ver_pedido(id_pedido):
        r = entrada("ventas")
        if r:
            return r
        p = est.pedidos.get(id_pedido)
        if not p:
            return jsonify(error="no existe"), 404
        return jsonify(id_pedido=p["id_pedido"], estado=p["estado"], total=p["total"])

    # ---------- inventario ----------
    @app.get("/inventario/api/v1/stock")
    def stock():
        r = entrada("inventario")
        if r:
            return r
        if est.modos["inventario"] == "contrato":
            return jsonify(stock="mal")
        return jsonify(stock=[{"id": p["id"], "disponible": p["stock"]} for p in est.productos.values()])

    # ---------- citas ----------
    @app.get("/citas/api/v1/disponibilidad")
    def disponibilidad():
        r = entrada("citas")
        if r:
            return r
        if est.modos["citas"] == "contrato":
            return jsonify(horarios="mal")
        return jsonify(horarios=[{"hora": h, "profesional": pr} for h, pr in HORARIOS])

    return app
