"""Prueba la conexion a PostgreSQL en la nube: crea el esquema, inserta, lee y limpia. NO imprime credenciales.

  RGB_DATABASE_URL=postgresql://...  python scripts/probar_postgres.py
Captura la salida (con la fecha visible) como evidencia de la integracion con la base en la nube.
"""
import os
import sys
import warnings
from datetime import datetime
from urllib.parse import urlparse

warnings.simplefilter("ignore")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from app.config import cargar_config               # noqa: E402
from app.db import BD, a_texto_fecha               # noqa: E402
from scripts.inicializar_bd import cargar_base     # noqa: E402

url = cargar_config()["DATABASE_URL"]
if not url.startswith(("postgresql://", "postgres://")):
    raise SystemExit("RGB_DATABASE_URL no apunta a PostgreSQL.")
host = urlparse(url).hostname
bd = BD(url)
print(f"Fecha: {datetime.now():%d-%m-%Y %H:%M} | host: {host} | usuario/clave: ocultos")
print("Version:", bd.escalar("SELECT version()"))
bd.crear_esquema()
cargar_base(bd, datetime.now())
tablas = bd.todos("SELECT table_name FROM information_schema.tables WHERE table_schema = 'public' ORDER BY 1")
print(f"Tablas ({len(tablas)}):", ", ".join(t["table_name"] for t in tablas))
print("Roles:", [r["nombre"] for r in bd.todos("SELECT nombre FROM rol ORDER BY id_rol")])
idu = bd.insertar("INSERT INTO usuario (correo, nombres, apellidos, password_hash, creado_en) VALUES (?, 'Prueba', 'Nube', '!x', ?)",
                  ("prueba-nube@rgbeauty.test", a_texto_fecha(datetime.now())), "id_usuario")
print("Insercion OK, id_usuario =", idu, "| lectura:", bd.uno("SELECT correo, activo FROM usuario WHERE id_usuario = ?", (idu,)))
try:
    bd.ejecutar("INSERT INTO usuario (correo, nombres, apellidos, password_hash, creado_en) VALUES (?, 'X', 'Y', 'h', ?)",
                ("prueba-nube@rgbeauty.test", a_texto_fecha(datetime.now())))
except bd.IntegrityError as e:
    bd.rollback()
    print("Restriccion UNIQUE verificada: el motor rechazo el correo duplicado.")
bd.ejecutar("DELETE FROM usuario WHERE id_usuario = ?", (idu,))
bd.commit()
print("Limpieza OK. Integracion con PostgreSQL verificada.")
bd.cerrar()
