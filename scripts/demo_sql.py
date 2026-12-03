"""Demostracion de datos: crea el esquema, inserta datos ficticios, ejecuta consultas y prueba restricciones.
Funciona con SQLite (por defecto) o con PostgreSQL si RGB_DATABASE_URL apunta a uno. Deja la salida en evidencias/sql_demo.txt."""
import os
import platform
import sys
import tempfile
import warnings
from datetime import datetime

warnings.simplefilter("ignore")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from app.config import RAIZ                                   # noqa: E402
from app.db import BD                                         # noqa: E402
from scripts.inicializar_bd import cargar_base, cargar_demo   # noqa: E402

out = []


def p(s=""):
    out.append(s)
    print(s)


def tabla(filas):
    if not filas:
        p("(0 filas)")
        return
    cols = list(filas[0].keys())
    w = [max(len(c), *(len(str(f[c])) for f in filas)) for c in cols]
    p(" | ".join(c.ljust(w[i]) for i, c in enumerate(cols)))
    p("-+-".join("-" * x for x in w))
    for f in filas:
        p(" | ".join(str(f[c]).ljust(w[i]) for i, c in enumerate(cols)))
    p(f"({len(filas)} filas)")


url = os.environ.get("RGB_DATABASE_URL") or "sqlite:///" + os.path.join(tempfile.mkdtemp(), "demo.db")
bd = BD(url)
p(f"DEMOSTRACION DE DATOS | fecha: {datetime.now():%d-%m-%Y %H:%M} | motor: {bd.motor} | Python {platform.python_version()}")
p("=" * 100)
bd.crear_esquema()
os.environ.setdefault("RGB_CLAVE_DUENA", "Demo-Duena-2026x")
os.environ.setdefault("RGB_CLAVE_ASISTENTE", "Demo-Asistente-2026x")
cargar_base(bd, datetime.now())
cargar_demo(bd, datetime.now())
p("[1] Esquema creado y datos ficticios cargados")
for t in ("usuario", "rol", "permiso", "rol_permiso", "modulo_externo", "pagina", "bloque_pagina"):
    p(f"    {t}: {bd.escalar(f'SELECT COUNT(*) FROM {t}')} filas")
p("\n[2] Q1. Usuarios, rol y cantidad de permisos")
tabla(bd.todos("SELECT u.correo, r.nombre AS rol, COUNT(rp.id_permiso) AS permisos FROM usuario u JOIN usuario_rol ur ON ur.id_usuario = u.id_usuario "
               "JOIN rol r ON r.id_rol = ur.id_rol JOIN rol_permiso rp ON rp.id_rol = r.id_rol GROUP BY u.correo, r.nombre ORDER BY u.correo"))
p("\n[3] Q2. Permisos efectivos de la asistente")
tabla(bd.todos("SELECT p.codigo FROM usuario u JOIN usuario_rol ur ON ur.id_usuario = u.id_usuario JOIN rol_permiso rp ON rp.id_rol = ur.id_rol "
               "JOIN permiso p ON p.id_permiso = rp.id_permiso WHERE u.correo = 'asistente@rgbeauty.test' ORDER BY p.codigo"))
p("\n[4] Q3. Paginas con estado, autora y cantidad de bloques")
tabla(bd.todos("SELECT pg.slug, pg.estado, a.nombres AS autora, COUNT(b.id_bloque) AS bloques FROM pagina pg JOIN usuario a ON a.id_usuario = pg.id_autor "
               "LEFT JOIN bloque_pagina b ON b.id_pagina = pg.id_pagina GROUP BY pg.slug, pg.estado, a.nombres, pg.id_pagina ORDER BY pg.id_pagina"))
p("\n[5] Pruebas de integridad (el motor debe RECHAZAR todo salvo el ultimo caso)")
H = "'2026-11-25 10:00:00'"
casos = [("Correo de usuario duplicado (UNIQUE)", f"INSERT INTO usuario (correo,nombres,apellidos,password_hash,creado_en) VALUES ('duena@rgbeauty.test','X','Y','h',{H})", False),
         ("Rol inexistente (FOREIGN KEY)", "INSERT INTO usuario_rol VALUES (2,99)", False),
         ("Par rol-permiso repetido (PRIMARY KEY)", "INSERT INTO rol_permiso VALUES (1,5)", False),
         ("Slug de pagina repetido (UNIQUE)", f"INSERT INTO pagina (slug,titulo,estado,id_autor,version,creada_en) VALUES ('inicio','Otra','BORRADOR',1,1,{H})", False),
         ("Estado de pagina fuera del dominio (CHECK)", f"INSERT INTO pagina (slug,titulo,estado,id_autor,version,creada_en) VALUES ('x','X','ARCHIVADA',1,1,{H})", False),
         ("Pagina PUBLICADA sin publicador (CHECK compuesto)", f"INSERT INTO pagina (slug,titulo,estado,id_autor,version,creada_en) VALUES ('y','Y','PUBLICADA',2,1,{H})", False),
         ("Timeout de modulo fuera de rango (CHECK)", "INSERT INTO modulo_externo (nombre,base_url,version_contrato,timeout_ms,estado) VALUES ('o','u','v1',50000,'ACTIVO')", False),
         ("Intentos fallidos negativos (CHECK)", f"INSERT INTO usuario (correo,nombres,apellidos,password_hash,intentos_fallidos,creado_en) VALUES ('z@x.test','Z','Z','h',-1,{H})", False),
         ("Bloque con orden repetido en la misma pagina (UNIQUE)", "INSERT INTO bloque_pagina (id_pagina,orden,tipo,contenido) VALUES (1,1,'TEXTO','x')", False),
         ("Bloque con tipo invalido (CHECK)", "INSERT INTO bloque_pagina (id_pagina,orden,tipo,contenido) VALUES (1,9,'VIDEO','x')", False),
         ("Evento de integracion de un modulo inexistente (FOREIGN KEY)", f"INSERT INTO evento_integracion (id_modulo,metodo,ruta,resultado,duracion_ms,fecha) VALUES (99,'GET','/x','OK',1,{H})", False),
         ("Pagina BORRADOR valida (debe ser ACEPTADA)", f"INSERT INTO pagina (slug,titulo,estado,id_autor,version,creada_en) VALUES ('preguntas-frecuentes','Preguntas frecuentes','BORRADOR',2,1,{H})", True)]
todo = True
for i, (nombre, sql, debe) in enumerate(casos, 1):
    try:
        bd.ejecutar(sql)
        res = "ACEPTADO"
    except bd.IntegrityError as e:
        bd.rollback()
        res = "RECHAZADO"
    esp = "ACEPTADO" if debe else "RECHAZADO"
    todo &= res == esp
    p(f"    I{i:02d} {nombre}\n        resultado: {res} (esperado: {esp}) {'[OK]' if res == esp else '[FALLA]'}")
bd.rollback()
if not bd.es_pg:
    p("\n[6] Indices usados por las consultas frecuentes (EXPLAIN QUERY PLAN)")
    for sql in ("SELECT * FROM pagina WHERE estado = 'PUBLICADA'", "SELECT * FROM auditoria WHERE fecha > '2026-01-01'", "SELECT * FROM pagina WHERE slug = 'inicio'"):
        plan = " ".join(str(f[3]) for f in bd.con.execute("EXPLAIN QUERY PLAN " + sql).fetchall())
        p(f"    {sql}\n        -> {plan}")
p("\n[7] Almacenamiento flexible (JSON) dentro del mismo motor: escritura y lectura de evento_integracion.detalle")
import json
bd.ejecutar("INSERT INTO evento_integracion (id_modulo, metodo, ruta, resultado, http_status, duracion_ms, detalle, fecha) "
            "VALUES (?, 'GET', '/productos', 'CONTRATO_INVALIDO', 200, 42, ?, ?)",
            (bd.escalar("SELECT id_modulo FROM modulo_externo WHERE nombre = 'ventas'"),
             json.dumps({"motivo": "$.items[0].id: tipo str, se esperaba int", "intento": 1}), datetime.now().strftime("%Y-%m-%d %H:%M:%S")))
p("    escritura: evento con detalle " + json.dumps({"motivo": "$.items[0].id: tipo str, se esperaba int", "intento": 1}))
campo = "detalle->>'motivo'" if bd.es_pg else "json_extract(detalle, '$.motivo')"
tabla(bd.todos(f"SELECT m.nombre AS modulo, e.resultado, {campo} AS motivo_json FROM evento_integracion e JOIN modulo_externo m ON m.id_modulo = e.id_modulo"))
bd.commit()

p("\nRESUMEN: " + ("todas las verificaciones se comportaron como se esperaba" if todo else "HAY FALLAS"))
os.makedirs(os.path.join(RAIZ, "evidencias"), exist_ok=True)
open(os.path.join(RAIZ, "evidencias", "sql_demo.txt" if not bd.es_pg else "sql_demo_postgres.txt"), "w", encoding="utf-8").write("\n".join(out))
sys.exit(0 if todo else 1)
