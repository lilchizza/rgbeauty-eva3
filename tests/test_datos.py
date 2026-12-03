import sqlite3

from app.reglas import ReglaNegocioError
from app.servicios import crear_pagina

from .base import FIJO, Entorno

TABLAS = {"usuario", "rol", "permiso", "usuario_rol", "rol_permiso", "modulo_externo", "pagina", "bloque_pagina",
          "token_recuperacion", "auditoria", "evento_integracion", "solicitud_idempotente"}


class Datos(Entorno):
    def test_PD01_el_esquema_crea_las_12_tablas_y_los_datos_base(self):
        bd = self.bd()
        tablas = {f["name"] for f in bd.todos("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")}
        self.assertEqual(tablas, TABLAS)
        self.assertEqual(bd.escalar("SELECT COUNT(*) FROM permiso"), 7)
        self.assertEqual(bd.escalar("SELECT COUNT(*) FROM rol_permiso"), 10)       # duena 7 + asistente 3
        self.assertEqual(bd.escalar("SELECT COUNT(*) FROM modulo_externo"), 3)
        bd.cerrar()

    def test_PD02_el_motor_rechaza_datos_invalidos(self):
        bd = self.bd()
        H = "2026-11-25 10:00:00"
        casos = [
            ("correo duplicado", f"INSERT INTO usuario (correo,nombres,apellidos,password_hash,creado_en) VALUES ('duena@rgbeauty.test','X','Y','h','{H}')", False),
            ("rol inexistente (FK)", "INSERT INTO usuario_rol VALUES (2,99)", False),
            ("par rol-permiso repetido (PK)", "INSERT INTO rol_permiso VALUES (1,5)", False),
            ("slug duplicado", f"INSERT INTO pagina (slug,titulo,estado,id_autor,version,creada_en) VALUES ('inicio','Otra','BORRADOR',1,1,'{H}')", False),
            ("estado fuera del dominio", f"INSERT INTO pagina (slug,titulo,estado,id_autor,version,creada_en) VALUES ('x','X','ARCHIVADA',1,1,'{H}')", False),
            ("publicada sin publicador", f"INSERT INTO pagina (slug,titulo,estado,id_autor,version,creada_en) VALUES ('y','Y','PUBLICADA',2,1,'{H}')", False),
            ("timeout fuera de rango", "INSERT INTO modulo_externo (nombre,base_url,version_contrato,timeout_ms,estado) VALUES ('o','u','v1',50000,'ACTIVO')", False),
            ("intentos negativos", f"INSERT INTO usuario (correo,nombres,apellidos,password_hash,intentos_fallidos,creado_en) VALUES ('z@x.test','Z','Z','h',-1,'{H}')", False),
            ("bloque con orden repetido", "INSERT INTO bloque_pagina (id_pagina,orden,tipo,contenido) VALUES (1,1,'TEXTO','x')", False),
            ("bloque con tipo invalido", "INSERT INTO bloque_pagina (id_pagina,orden,tipo,contenido) VALUES (1,9,'VIDEO','x')", False),
            ("evento con modulo inexistente", f"INSERT INTO evento_integracion (id_modulo,metodo,ruta,resultado,duracion_ms,fecha) VALUES (99,'GET','/x','OK',1,'{H}')", False),
            ("pagina valida", f"INSERT INTO pagina (slug,titulo,estado,id_autor,version,creada_en) VALUES ('faq','Preguntas','BORRADOR',2,1,'{H}')", True),
        ]
        for nombre, sql, debe in casos:
            try:
                bd.ejecutar(sql)
                ok = True
            except sqlite3.IntegrityError:
                ok = False
            self.assertEqual(ok, debe, nombre)
        bd.rollback()
        bd.cerrar()

    def test_PD03_las_consultas_frecuentes_usan_indices(self):
        bd = self.bd()
        for sql, indice in [("SELECT * FROM pagina WHERE estado = 'PUBLICADA'", "ix_pagina_estado"),
                            ("SELECT * FROM auditoria WHERE fecha > '2026-01-01'", "ix_auditoria_fecha"),
                            ("SELECT * FROM auditoria WHERE id_usuario = 1", "ix_auditoria_usuario"),
                            ("SELECT * FROM evento_integracion WHERE id_modulo = 1 AND fecha > '2026-01-01'", "ix_evento_modulo_fecha"),
                            ("SELECT * FROM pagina WHERE slug = 'inicio'", "sqlite_autoindex_pagina_1"),
                            ("SELECT * FROM bloque_pagina WHERE id_pagina = 1 ORDER BY orden", "sqlite_autoindex_bloque_pagina_1")]:
            plan = " ".join(str(f[3]) for f in bd.con.execute("EXPLAIN QUERY PLAN " + sql).fetchall())
            self.assertIn(indice, plan, sql)
        bd.cerrar()

    def test_PD04_consultas_de_permisos_y_paginas_son_coherentes_con_el_modelo(self):
        bd = self.bd()
        q1 = bd.todos("SELECT u.correo, r.nombre AS rol, COUNT(rp.id_permiso) AS permisos FROM usuario u JOIN usuario_rol ur ON ur.id_usuario=u.id_usuario "
                      "JOIN rol r ON r.id_rol=ur.id_rol JOIN rol_permiso rp ON rp.id_rol=r.id_rol GROUP BY u.correo, r.nombre ORDER BY u.correo")
        self.assertEqual([(f["rol"], f["permisos"]) for f in q1], [("ASISTENTE", 3), ("DUENA", 7)])
        q3 = bd.todos("SELECT pg.slug, pg.estado, COUNT(b.id_bloque) AS bloques FROM pagina pg LEFT JOIN bloque_pagina b ON b.id_pagina=pg.id_pagina GROUP BY pg.slug, pg.estado ORDER BY pg.slug")
        self.assertEqual({f["slug"]: (f["estado"], f["bloques"]) for f in q3}["inicio"], ("PUBLICADA", 2))
        bd.cerrar()

    def test_PD05_si_algo_falla_a_mitad_no_queda_una_pagina_a_medias(self):
        bd = self.bd()
        with self.assertRaises(ReglaNegocioError):
            crear_pagina(bd, 1, "Pagina sin texto", "   ", FIJO)             # inserta la pagina y luego falla al guardar bloques
        bd.rollback()
        self.assertIsNone(bd.uno("SELECT 1 AS x FROM pagina WHERE slug = 'pagina-sin-texto'"))
        bd.cerrar()

    def test_PD06_al_borrar_una_pagina_se_borran_sus_bloques(self):
        bd = self.bd()
        self.assertEqual(bd.escalar("SELECT COUNT(*) FROM bloque_pagina WHERE id_pagina = 1"), 2)
        bd.ejecutar("DELETE FROM pagina WHERE id_pagina = 1")
        self.assertEqual(bd.escalar("SELECT COUNT(*) FROM bloque_pagina WHERE id_pagina = 1"), 0)
        bd.rollback()
        bd.cerrar()

    def test_PD07_el_esquema_postgresql_se_genera_con_identidad_y_jsonb(self):
        from app.db import esquema_sql
        pg, lite = esquema_sql("postgresql"), esquema_sql("sqlite")
        self.assertIn("GENERATED BY DEFAULT AS IDENTITY", pg)
        self.assertIn("JSONB", pg)
        self.assertNotIn("@PK@", pg + lite)
        self.assertNotIn("@JSON@", pg + lite)
        self.assertEqual(pg.count("CREATE TABLE"), 12)
