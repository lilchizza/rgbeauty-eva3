"""Verificacion del sitio en un navegador real (Chromium): errores de consola, recursos que fallan, desborde horizontal
en movil y escritorio, e imagenes sin cargar. Requiere: pip install playwright && playwright install chromium

    python scripts/verificar_sitio.py            # levanta la app de demostracion sola y escribe evidencias/verificacion_sitio.txt
"""
import os, sys, tempfile, threading, time
RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, RAIZ)
from playwright.sync_api import sync_playwright
from werkzeug.serving import make_server
from app import create_app

def main():
    from datetime import datetime
    from app import seguridad
    from app.db import BD
    from app.sim_modulos import crear_app_sim
    from scripts.inicializar_bd import cargar_base, cargar_demo
    seguridad.ITERACIONES = 2000
    tmp = tempfile.mkdtemp(); url_bd = "sqlite:///" + os.path.join(tmp, "v.db")
    os.environ["RGB_CLAVE_DUENA"], os.environ["RGB_CLAVE_ASISTENTE"] = "Duena-Verif-2026x", "Asistente-Verif-2026x"
    app = create_app({"DATABASE_URL": url_bd, "SECRETO_MODULOS": "verif", "SECRET_KEY": "verif", "FOTOS_DIR": os.path.join(tmp, "fotos"), "CORREOS_LOG": os.path.join(tmp, "c.log")})
    sim = crear_app_sim("verif", lento_s=1.0)
    s_sim, srv = make_server("127.0.0.1", 0, sim, threaded=True), make_server("127.0.0.1", 0, app, threaded=True)
    for x in (s_sim, srv):
        threading.Thread(target=x.serve_forever, daemon=True).start()
    bd = BD(url_bd); cargar_base(bd, datetime.now()); cargar_demo(bd, datetime.now())
    for n in ("citas", "ventas", "inventario"):
        bd.ejecutar("UPDATE modulo_externo SET base_url = ?, timeout_ms = 500 WHERE nombre = ?", (f"http://127.0.0.1:{s_sim.server_port}/{n}/api/v1", n))
    bd.commit()
    base = f"http://127.0.0.1:{srv.server_port}"
    rutas = ["/", "/servicios", "/catalogo", "/catalogo?cat=profesionales", "/catalogo?cat=accesorios", "/reservar", "/carrito", "/admin/ingresar"]
    lineas, fallos = [], 0
    with sync_playwright() as p:
        nav = p.chromium.launch()
        for nombre, ancho, alto in (("movil 390px", 390, 800), ("escritorio 1280px", 1280, 800)):
            pg = nav.new_page(viewport={"width": ancho, "height": alto}); errores = []
            pg.on("console", lambda m: errores.append(m.text) if m.type in ("error", "warning") else None)
            pg.on("requestfailed", lambda r: errores.append("fallo " + r.url))
            pg.on("response", lambda r: errores.append(f"{r.status} {r.url}") if r.status >= 400 else None)
            for ruta in rutas:
                errores.clear(); pg.goto(base + ruta); pg.wait_for_load_state("networkidle")
                pg.evaluate("window.scrollTo(0, document.body.scrollHeight)"); pg.wait_for_timeout(400)   # activa las imagenes con carga diferida
                desborde = pg.evaluate("document.documentElement.scrollWidth - window.innerWidth")
                rotas = pg.evaluate("[...document.images].filter(i=>!i.complete||i.naturalWidth===0).map(i=>i.src)")
                ok = desborde <= 0 and not rotas and not errores
                fallos += (not ok)
                lineas.append(f"[{'OK ' if ok else 'ERR'}] {nombre:18} {ruta:32} desborde={max(desborde,0)}px imagenes_rotas={len(rotas)} errores={len(errores)} {errores[:2]}")
        nav.close()
    srv.shutdown(); s_sim.shutdown()
    salida = "\n".join(lineas) + f"\n\nResultado: {len(lineas)-fallos}/{len(lineas)} verificaciones sin problemas\n"
    print(salida)
    os.makedirs(os.path.join(RAIZ, "evidencias"), exist_ok=True)
    open(os.path.join(RAIZ, "evidencias", "verificacion_sitio.txt"), "w", encoding="utf-8").write(salida)
    return 1 if fallos else 0

if __name__ == "__main__":
    sys.exit(main())
