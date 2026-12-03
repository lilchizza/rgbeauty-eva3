"""Toma las capturas de pantalla del informe con una base temporal, datos ficticios y modulos simulados.
Requiere: pip install playwright && playwright install chromium"""
import os
import sys
import tempfile
import threading
import warnings

warnings.simplefilter("ignore")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from datetime import datetime                                             # noqa: E402
from playwright.sync_api import sync_playwright                          # noqa: E402
from werkzeug.serving import make_server                                 # noqa: E402
from app import create_app, seguridad                                    # noqa: E402
from app.db import BD                                                    # noqa: E402
from app.sim_modulos import crear_app_sim                                # noqa: E402
from scripts.inicializar_bd import cargar_base, cargar_demo              # noqa: E402

seguridad.ITERACIONES = 2000
SECRETO, CD, CA = "secreto-capturas", "Duena-Captura-2026x", "Asistente-Captura-2026x"
salida = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "evidencias", "capturas")
os.makedirs(salida, exist_ok=True)

d = tempfile.mkdtemp()
url_bd = "sqlite:///" + os.path.join(d, "c.db")
app = create_app({"DATABASE_URL": url_bd, "SECRETO_MODULOS": SECRETO, "SECRET_KEY": "k-capturas", "CORREOS_LOG": os.path.join(d, "c.log")})
sim = crear_app_sim(SECRETO, lento_s=1.0)
s_sim, s_app = make_server("127.0.0.1", 0, sim, threaded=True), make_server("127.0.0.1", 0, app, threaded=True)
for s in (s_sim, s_app):
    threading.Thread(target=s.serve_forever, daemon=True).start()
os.environ["RGB_CLAVE_DUENA"], os.environ["RGB_CLAVE_ASISTENTE"] = CD, CA
bd = BD(url_bd)
cargar_base(bd, datetime.now())
cargar_demo(bd, datetime.now())
for n in ("citas", "ventas", "inventario"):
    bd.ejecutar("UPDATE modulo_externo SET base_url = ?, timeout_ms = 500 WHERE nombre = ?", (f"http://127.0.0.1:{s_sim.server_port}/{n}/api/v1", n))
bd.commit()
BASE = f"http://127.0.0.1:{s_app.server_port}"


def foto(pg, nombre, completa=True):
    pg.screenshot(path=os.path.join(salida, nombre + ".png"), full_page=completa)
    print("captura", nombre)


def entrar(ctx, correo, clave):
    pg = ctx.new_page()
    pg.goto(BASE + "/admin/ingresar")
    pg.fill("#correo", correo)
    pg.fill("#clave", clave)
    pg.click("button[type=submit]")
    return pg


with sync_playwright() as p:
    nav = p.chromium.launch()
    esc = nav.new_context(viewport={"width": 1180, "height": 800})
    pg = esc.new_page()
    pg.goto(BASE + "/"); foto(pg, "F01_inicio")
    pg.goto(BASE + "/catalogo"); foto(pg, "F02_catalogo")
    pg.fill("#c1", "2"); pg.click("form:has(input[name=id][value='1']) button[type=submit]")
    foto(pg, "F03_carrito")
    pg.fill("#nombre", "Maria Perez"); pg.fill("#rut", "12.345.678-9"); pg.fill("#correo", "sin-arroba"); pg.fill("#telefono", "123")
    pg.click("text=Confirmar pedido"); foto(pg, "F04_validaciones")
    pg.fill("#nombre", "Maria Perez Soto"); pg.fill("#rut", "12.345.678-5"); pg.fill("#correo", "maria@correo.test"); pg.fill("#telefono", "+56 9 1111 1111")
    pg.click("text=Confirmar pedido"); foto(pg, "F05_pedido")
    pg.goto(BASE + "/servicios"); foto(pg, "F17_servicios")
    pg.goto(BASE + "/reservar?servicio=1&fecha=" + datetime.now().date().isoformat()); foto(pg, "F06_reservar")
    sim.estado.modos["citas"] = "lento"
    pg.goto(BASE + "/reservar?servicio=1&fecha=" + datetime.now().date().isoformat()); foto(pg, "F07_citas_caido")
    sim.estado.modos["citas"] = "ok"
    pg2 = esc.new_page(); pg2.goto(BASE + "/admin/ingresar"); pg2.fill("#correo", "duena@rgbeauty.test"); pg2.fill("#clave", "incorrecta"); pg2.click("button[type=submit]"); foto(pg2, "F08_login_error")
    a = nav.new_context(viewport={"width": 1180, "height": 800}); pa = entrar(a, "asistente@rgbeauty.test", CA)
    pa.goto(BASE + "/admin/paginas"); foto(pa, "F09_contenido_asistente")
    pa.goto(BASE + "/admin/productos"); foto(pa, "F10_productos_asistente")
    import io
    from PIL import Image, ImageDraw
    img = Image.new("RGB", (600, 600), (255, 255, 255)); ImageDraw.Draw(img).rounded_rectangle((200, 90, 400, 520), 40, fill=(243, 234, 225), outline=(142, 31, 72), width=6)
    ImageDraw.Draw(img).text((250, 290), "FOTO DE PRUEBA", fill=(142, 31, 72)); buf = io.BytesIO(); img.save(buf, "PNG")
    pa.set_input_files("#f4", files=[{"name": "oxidante.png", "mimeType": "image/png", "buffer": buf.getvalue()}])
    pa.click("form[action$='/productos/4/foto'] button[type=submit]"); foto(pa, "F18_foto_subida")
    pa.click("form[action$='/productos/4/foto/quitar'] button[type=submit]")
    du = nav.new_context(viewport={"width": 1180, "height": 800}); pd = entrar(du, "duena@rgbeauty.test", CD)
    pd.goto(BASE + "/admin/paginas"); foto(pd, "F11_contenido_duena")
    pd.goto(BASE + "/admin/usuarios"); foto(pd, "F12_usuarios")
    pd.goto(BASE + "/admin/modulos"); pd.click("text=Verificar conexión ahora"); foto(pd, "F13_modulos")
    pd.goto(BASE + "/admin/auditoria"); foto(pd, "F14_auditoria")
    mov = nav.new_context(viewport={"width": 390, "height": 800}, device_scale_factor=2)
    pm = mov.new_page(); pm.goto(BASE + "/"); foto(pm, "F15_movil_inicio")
    pm.goto(BASE + "/catalogo"); foto(pm, "F16_movil_catalogo", True)
    nav.close()
