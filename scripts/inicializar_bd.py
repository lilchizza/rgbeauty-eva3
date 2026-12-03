"""Crea el esquema, carga los datos base (roles, permisos, modulos) y, con --demo, usuarios y paginas FICTICIOS.

Uso:  python scripts/inicializar_bd.py --demo
Las contrasenas de los usuarios demo se generan al azar y se muestran UNA vez; nunca quedan en el codigo.
Si prefieres definirlas tu: RGB_CLAVE_DUENA y RGB_CLAVE_ASISTENTE (variables de entorno).
"""
import argparse
import warnings
import os
import secrets
import sys
from datetime import datetime

warnings.simplefilter("ignore")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from app.config import cargar_config                    # noqa: E402
from app.db import BD, a_texto_fecha                    # noqa: E402
from app.seguridad import hashear_password              # noqa: E402

PERMISOS = [("CONTENIDO_EDITAR", "Crear y editar paginas en borrador"),
            ("CONTENIDO_PUBLICAR", "Publicar o despublicar paginas"),
            ("PRODUCTO_EDITAR", "Editar descripcion de productos (via modulo de ventas)"),
            ("PRECIO_EDITAR", "Cambiar precios (via modulo de ventas)"),
            ("USUARIO_GESTIONAR", "Crear, desactivar usuarios y asignar roles"),
            ("AUDITORIA_VER", "Ver auditoria y estado de los modulos"),
            ("AGENDA_VER", "Ver la agenda (consulta al modulo de citas)")]
ROL_PERMISOS = {"DUENA": [p[0] for p in PERMISOS], "ASISTENTE": ["CONTENIDO_EDITAR", "PRODUCTO_EDITAR", "AGENDA_VER"]}
MODULOS = [("citas", "http://127.0.0.1:5001/citas/api/v1"), ("ventas", "http://127.0.0.1:5001/ventas/api/v1"),
           ("inventario", "http://127.0.0.1:5001/inventario/api/v1")]


def cargar_base(bd, ahora):
    for nombre, desc in (("DUENA", "Propietaria: todas las funciones"), ("ASISTENTE", "Edita contenido y productos; no gestiona precios ni usuarios")):
        if not bd.uno("SELECT 1 AS x FROM rol WHERE nombre = ?", (nombre,)):
            bd.ejecutar("INSERT INTO rol (nombre, descripcion) VALUES (?, ?)", (nombre, desc))
    for codigo, desc in PERMISOS:
        if not bd.uno("SELECT 1 AS x FROM permiso WHERE codigo = ?", (codigo,)):
            bd.ejecutar("INSERT INTO permiso (codigo, descripcion) VALUES (?, ?)", (codigo, desc))
    for rol, codigos in ROL_PERMISOS.items():
        for c in codigos:
            if not bd.uno("SELECT 1 AS x FROM rol_permiso rp JOIN rol r ON r.id_rol = rp.id_rol JOIN permiso p ON p.id_permiso = rp.id_permiso "
                          "WHERE r.nombre = ? AND p.codigo = ?", (rol, c)):
                bd.ejecutar("INSERT INTO rol_permiso (id_rol, id_permiso) SELECT r.id_rol, p.id_permiso FROM rol r, permiso p "
                            "WHERE r.nombre = ? AND p.codigo = ?", (rol, c))
    for nombre, url in MODULOS:
        if not bd.uno("SELECT 1 AS x FROM modulo_externo WHERE nombre = ?", (nombre,)):
            bd.ejecutar("INSERT INTO modulo_externo (nombre, base_url, version_contrato, timeout_ms, estado) VALUES (?, ?, 'v1', 3000, 'ACTIVO')", (nombre, url))
    bd.commit()


def cargar_demo(bd, ahora):
    ts = a_texto_fecha(ahora)
    claves = {}
    for correo, nombres, apellidos, rol, var in (("duena@rgbeauty.test", "Romina", "Guzmán", "DUENA", "RGB_CLAVE_DUENA"),
                                                 ("asistente@rgbeauty.test", "Ana", "Muñoz", "ASISTENTE", "RGB_CLAVE_ASISTENTE")):
        if bd.uno("SELECT 1 AS x FROM usuario WHERE correo = ?", (correo,)):
            continue
        clave = os.environ.get(var) or secrets.token_urlsafe(12) + "7"
        uid = bd.insertar("INSERT INTO usuario (correo, nombres, apellidos, password_hash, activo, creado_en) VALUES (?, ?, ?, ?, 1, ?)",
                          (correo, nombres, apellidos, hashear_password(clave), ts), "id_usuario")
        bd.ejecutar("INSERT INTO usuario_rol (id_usuario, id_rol) SELECT CAST(? AS INTEGER), id_rol FROM rol WHERE nombre = ?", (uid, rol))
        claves[correo] = clave
    duena = bd.escalar("SELECT id_usuario FROM usuario WHERE correo = 'duena@rgbeauty.test'")
    asistente = bd.escalar("SELECT id_usuario FROM usuario WHERE correo = 'asistente@rgbeauty.test'")
    paginas = [("inicio", "R&G Beauty Spa", "PUBLICADA", duena, ["<p>En R&G Beauty Spa encuentras productos para el cabello, desde accesorios hasta líneas profesionales para darle el tratamiento que merece.</p>",
                                                                   "<p>Conoce también nuestros servicios de peluquería y reserva tu hora en línea.</p>"]),
               ("servicios", "Nuestros servicios", "PUBLICADA", duena, ["<p>Corte y peinado, coloración y tratamientos capilares con productos profesionales.</p>"]),
               ("ofertas-de-primavera", "Ofertas de primavera", "EN_REVISION", asistente, ["<p>Descuentos en productos seleccionados durante la temporada.</p>"]),
               ("resultados", "Resultados de tratamientos", "BORRADOR", asistente, ["<p>Próximamente: casos con autorización de las clientas.</p>"])]
    for slug, titulo, estado, autor, bloques in paginas:
        if bd.uno("SELECT 1 AS x FROM pagina WHERE slug = ?", (slug,)):
            continue
        pub = (duena, ts) if estado == "PUBLICADA" else (None, None)
        idp = bd.insertar("INSERT INTO pagina (slug, titulo, estado, id_autor, id_publicador, version, creada_en, publicada_en) VALUES (?, ?, ?, ?, ?, 1, ?, ?)",
                          (slug, titulo, estado, autor, pub[0], ts, pub[1]), "id_pagina")
        for i, b in enumerate(bloques, 1):
            bd.ejecutar("INSERT INTO bloque_pagina (id_pagina, orden, tipo, contenido) VALUES (?, ?, 'TEXTO', ?)", (idp, i, b))
    bd.commit()
    return claves


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--demo", action="store_true", help="agrega usuarios y paginas ficticios")
    ap.add_argument("--exportar-sql", action="store_true", help="escribe db/schema_postgres.sql y db/schema_sqlite.sql")
    a = ap.parse_args()
    if a.exportar_sql:
        from app.db import esquema_sql
        base = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "db")
        for motor in ("postgresql", "sqlite"):
            with open(os.path.join(base, f"schema_{motor}.sql"), "w", encoding="utf-8") as f:
                f.write(esquema_sql(motor))
        print("SQL exportado en db/")
        sys.exit(0)
    cfg = cargar_config()
    bd = BD(cfg["DATABASE_URL"])
    bd.crear_esquema()
    ahora = datetime.now().replace(microsecond=0)
    cargar_base(bd, ahora)
    print(f"Motor: {bd.motor} | esquema y datos base listos.")
    if a.demo:
        claves = cargar_demo(bd, ahora)
        for correo, clave in claves.items():
            print(f"  usuario demo {correo}  contrasena: {clave}   (anotala ahora: no se vuelve a mostrar)")
        if not claves:
            print("  los usuarios demo ya existian; no se cambiaron sus contrasenas.")
    bd.cerrar()
