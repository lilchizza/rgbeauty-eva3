"""Utilidades comunes de las pruebas: modulos simulados por HTTP, base temporal, usuarios conocidos y clientes web."""
import os
import re
import tempfile
import threading
import unittest
import warnings
from datetime import datetime, timedelta, timezone

from werkzeug.serving import make_server

from app import create_app, gateway, seguridad
from app.db import BD
from app.sim_modulos import crear_app_sim
from scripts.inicializar_bd import cargar_base, cargar_demo

warnings.simplefilter("ignore")
ITERACIONES_REALES = seguridad.ITERACIONES
seguridad.ITERACIONES = 2000          # solo para ir rapido en las pruebas; PS02 comprueba el valor real
SECRETO = "secreto-solo-para-pruebas"
CLAVE_DUENA, CLAVE_ASISTENTE = "Duena-Prueba-2026x", "Asistente-Prueba-2026x"
TIMEOUT_MS = 400                       # timeout corto para que las pruebas de falla no demoren
FIJO = datetime(2026, 11, 20, 12, 0, 0)

_sim = {}


def levantar_sim():
    """Inicia (una vez por proceso) los modulos simulados en un puerto libre."""
    if "srv" not in _sim:
        app = crear_app_sim(SECRETO, lento_s=1.0)
        srv = make_server("127.0.0.1", 0, app, threaded=True)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        _sim.update(srv=srv, app=app, url=f"http://127.0.0.1:{srv.server_port}")
    return _sim["app"].estado, _sim["url"]


class Reloj:
    """Hora real con un desplazamiento que las pruebas pueden avanzar (bloqueos, expiraciones, circuit breaker)."""

    def __init__(self):
        self.desfase = timedelta(0)

    def __call__(self):
        return datetime.now(timezone.utc).replace(tzinfo=None) + self.desfase

    def avanzar(self, segundos):
        self.desfase += timedelta(seconds=segundos)


class Entorno(unittest.TestCase):
    """Cada prueba parte con una base nueva (archivo temporal), datos de ejemplo y modulos simulados en estado 'ok'."""

    def setUp(self):
        self.sim, url = levantar_sim()
        self.sim.reiniciar()
        gateway.BREAKERS.clear()
        self.dir = tempfile.mkdtemp()
        self.url_bd = "sqlite:///" + os.path.join(self.dir, "t.db")
        self.reloj = Reloj()
        self.app = create_app({"DATABASE_URL": self.url_bd, "SECRETO_MODULOS": SECRETO, "SECRET_KEY": "clave-de-pruebas",
                               "RELOJ": self.reloj, "TESTING": True,
                               "CORREOS_LOG": os.path.join(self.dir, "correos.log"),
                               "FOTOS_DIR": os.path.join(self.dir, "fotos")})
        bd = BD(self.url_bd)
        cargar_base(bd, FIJO)
        claves = {}
        os.environ["RGB_CLAVE_DUENA"], os.environ["RGB_CLAVE_ASISTENTE"] = CLAVE_DUENA, CLAVE_ASISTENTE
        cargar_demo(bd, FIJO)
        bd.ejecutar("UPDATE modulo_externo SET timeout_ms = ?", (TIMEOUT_MS,))
        for n in ("citas", "ventas", "inventario"):
            bd.ejecutar("UPDATE modulo_externo SET base_url = ? WHERE nombre = ?", (f"{url}/{n}/api/v1", n))
        bd.commit()
        bd.cerrar()
        self.cliente = self.app.test_client()

    def tearDown(self):
        self.sim.reiniciar()

    # ----- acceso a la base y al estado de los simuladores -----
    def bd(self):
        return BD(self.url_bd)

    def modo(self, modulo, modo):
        self.sim.modos[modulo] = modo

    # ----- navegacion con CSRF -----
    def csrf(self, c=None):
        c = c or self.cliente
        if c.get("/").status_code != 200:
            raise AssertionError("no se pudo abrir el inicio")
        with c.session_transaction() as s:
            return s["csrf"]

    def post(self, url, datos=None, c=None, **kw):
        c = c or self.cliente
        d = dict(datos or {})
        d["csrf_token"] = self.csrf(c) if "csrf_token" not in d else d["csrf_token"]
        return c.post(url, data=d, **kw)

    def ingresar(self, correo="duena@rgbeauty.test", clave=CLAVE_DUENA, c=None):
        c = c or self.cliente
        return self.post("/admin/ingresar", {"correo": correo, "clave": clave}, c=c)

    def cliente_como(self, correo, clave):
        c = self.app.test_client()
        r = self.ingresar(correo, clave, c)
        self.assertEqual(r.status_code, 302, "el ingreso de prueba deberia funcionar")
        return c

    def texto(self, resp):
        return resp.get_data(as_text=True)

    def auditoria(self, accion=None):
        bd = self.bd()
        try:
            if accion:
                return bd.todos("SELECT * FROM auditoria WHERE accion = ? ORDER BY id_auditoria", (accion,))
            return bd.todos("SELECT * FROM auditoria ORDER BY id_auditoria")
        finally:
            bd.cerrar()


def token_csrf_de(html):
    m = re.search(r'name="csrf_token" value="([^"]+)"', html)
    return m.group(1) if m else None
