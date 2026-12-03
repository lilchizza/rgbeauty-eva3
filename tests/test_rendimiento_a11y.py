import os
import re
import statistics
import threading
import time
from html.parser import HTMLParser

import requests
from werkzeug.serving import make_server

from app.contraste import PARES, PROHIBIDOS, ratio
from app.gateway import ClienteModulo, agregar

from .base import CLAVE_DUENA, Entorno, SECRETO, token_csrf_de

UMBRAL_P95_MS = 500


class Rendimiento(Entorno):
    def test_PR01_gateway_agrega_tres_modulos_en_paralelo_con_latencias_reales_de_red(self):
        self.sim.latencias.update(ventas=0.080, citas=0.050, inventario=0.120)
        bd = self.bd()
        filas = {f["nombre"]: f for f in bd.todos("SELECT id_modulo, nombre, base_url, timeout_ms FROM modulo_externo")}
        bd.cerrar()
        cl = {n: ClienteModulo(f, SECRETO, reloj=self.reloj) for n, f in filas.items()}
        pagina = {"ventas": lambda: cl["ventas"].llamar("GET", "/productos"), "citas": lambda: cl["citas"].llamar("GET", "/disponibilidad"),
                  "inventario": lambda: cl["inventario"].llamar("GET", "/stock")}
        par, seq = [], []
        for _ in range(60):
            t0 = time.perf_counter()
            res = agregar(pagina)
            par.append((time.perf_counter() - t0) * 1000)
            self.assertTrue(all(v["estado"] == "OK" for v in res.values()))
        for _ in range(20):
            t0 = time.perf_counter()
            [f() for f in pagina.values()]
            seq.append((time.perf_counter() - t0) * 1000)
        q = statistics.quantiles(par, n=100)
        print(f"\n    [PR-01] paralelo (60): p50={statistics.median(par):.0f} ms p95={q[94]:.0f} ms max={max(par):.0f} ms | secuencial (20): p50={statistics.median(seq):.0f} ms | latencias 50/80/120 ms (umbral p95 <= {UMBRAL_P95_MS} ms)", end="")
        self.assertLessEqual(q[94], UMBRAL_P95_MS)
        self.assertLess(statistics.median(par), statistics.median(seq))

    def test_PR02_carga_concurrente_25_visitantes_comprando_sin_pedidos_duplicados(self):
        segundos = int(os.environ.get("PR02_SEGUNDOS", "15"))
        self.sim.productos[3]["stock"] = 10_000_000
        srv = make_server("127.0.0.1", 0, self.app, threaded=True)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        base = f"http://127.0.0.1:{srv.server_port}"
        lat_cat, lat_compra, errores, compras = [], [], [], []
        fin, lock = time.time() + segundos, threading.Lock()

        def visitante(n):
            s = requests.Session()
            while time.time() < fin:
                try:
                    t0 = time.perf_counter()
                    r = s.get(base + "/catalogo", timeout=10)
                    ms = (time.perf_counter() - t0) * 1000
                    csrf = token_csrf_de(r.text)
                    s.post(base + "/carrito/agregar", data={"id": 3, "cantidad": 1, "csrf_token": csrf}, timeout=10)
                    t0 = time.perf_counter()
                    r2 = s.post(base + "/carrito/pagar", data={"nombre": f"Visitante {n}", "rut": "12.345.678-5", "correo": "v@c.cl",
                                                               "telefono": "911111111", "csrf_token": csrf}, timeout=10, allow_redirects=False)
                    ms2 = (time.perf_counter() - t0) * 1000
                    with lock:
                        lat_cat.append(ms)
                        lat_compra.append(ms2)
                        if r.status_code != 200 or r2.status_code != 302:
                            errores.append((r.status_code, r2.status_code))
                        else:
                            compras.append(r2.headers["Location"])
                    s.cookies.clear()                              # visitante nuevo en cada vuelta
                except Exception as e:                             # noqa: BLE001
                    with lock:
                        errores.append(repr(e))
        hilos = [threading.Thread(target=visitante, args=(i,)) for i in range(25)]
        [h.start() for h in hilos]
        [h.join() for h in hilos]
        srv.shutdown()
        p95c, p95p = statistics.quantiles(lat_cat, n=100)[94], statistics.quantiles(lat_compra, n=100)[94]
        print(f"\n    [PR-02] {segundos} s, 25 visitantes: {len(compras)} compras, {len(errores)} errores | catalogo p50={statistics.median(lat_cat):.0f} ms p95={p95c:.0f} ms | compra p50={statistics.median(lat_compra):.0f} ms p95={p95p:.0f} ms | pedidos en ventas={len(self.sim.pedidos)}", end="")
        self.assertEqual(errores, [])
        self.assertGreater(len(compras), 25)
        self.assertEqual(len(set(compras)), len(compras), "cada compra debe tener un pedido distinto")
        self.assertEqual(len(self.sim.pedidos), len(compras), "ni pedidos de mas ni de menos en ventas")
        self.assertLess(p95c, 2000)
        self.assertLess(p95p, 2000)


class _Estructura(HTMLParser):
    def __init__(self):
        super().__init__()
        self.lang = self.h1 = self.saltar = 0
        self.ids, self.labels, self.campos, self.imgs_sin_alt, self.titulo = set(), set(), [], 0, False

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "html" and a.get("lang"): self.lang = 1
        if tag == "h1": self.h1 += 1
        if tag == "title": self.titulo = True
        if tag == "a" and a.get("class") == "saltar": self.saltar = 1
        if tag == "label" and a.get("for"): self.labels.add(a["for"])
        if tag in ("input", "select", "textarea") and a.get("type") != "hidden": self.campos.append(a)
        if tag == "img" and "alt" not in a: self.imgs_sin_alt += 1


class Accesibilidad(Entorno):
    def test_PA01_contraste_de_la_paleta_cumple_WCAG_AA_cuando_se_usa_segun_la_guia(self):
        rechazados = []
        for desc, fg, bg, minimo in PARES:
            x = ratio(fg, bg)
            print(f"\n    [PA-01] {x:5.2f}:1 (min {minimo}) {'OK   ' if x >= minimo else 'FALLA'} {desc}", end="")
            if x < minimo:
                rechazados.append(desc)
        for desc, fg, bg, minimo in PROHIBIDOS:
            x = ratio(fg, bg)
            print(f"\n    [PA-01] {x:5.2f}:1 (min {minimo}) USO PROHIBIDO EN LA GUIA -> {desc}", end="")
            self.assertLess(x, minimo)
        self.assertEqual(rechazados, [])

    def test_PA02_estructura_accesible_en_las_pantallas_principales(self):
        d = self.cliente_como("duena@rgbeauty.test", CLAVE_DUENA)
        fecha = self.reloj().date().isoformat()
        paginas = [(self.cliente, "/"), (self.cliente, "/catalogo"), (self.cliente, "/servicios"), (self.cliente, "/reservar"), (self.cliente, "/admin/ingresar"),
                   (d, "/admin/"), (d, "/admin/paginas"), (d, "/admin/productos"), (d, "/admin/usuarios")]
        self.post("/carrito/agregar", {"id": 1, "cantidad": 1})
        paginas.append((self.cliente, "/carrito"))
        for c, ruta in paginas:
            html = self.texto(c.get(ruta))
            p = _Estructura()
            p.feed(html)
            self.assertEqual((p.lang, p.titulo, p.saltar), (1, True, 1), ruta)
            self.assertGreaterEqual(p.h1, 1, ruta)
            self.assertEqual(p.imgs_sin_alt, 0, ruta)
            for campo in p.campos:
                self.assertTrue(campo.get("id") in p.labels, f"{ruta}: campo sin etiqueta {campo}")
        self.assertNotIn("style=", self.texto(self.cliente.get("/catalogo")))           # compatible con la CSP sin estilos en linea
