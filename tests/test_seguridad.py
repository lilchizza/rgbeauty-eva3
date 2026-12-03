import io
import os
import shutil
import sqlite3
from datetime import datetime, timedelta

from app import seguridad
from app.db import BD
from app.seguridad import (buscar_usuario_activo, hashear_password, intentar_login, login_vulnerable,
                           solicitar_recuperacion, usar_token, verificar_password)

from .base import CLAVE_ASISTENTE, CLAVE_DUENA, FIJO, ITERACIONES_REALES, Entorno


class Seguridad(Entorno):
    def test_PS01_inyeccion_sql_funciona_con_concatenacion_y_falla_con_consulta_parametrizada(self):
        payload = "x' OR '1'='1"
        bd = self.bd()
        self.assertGreater(len(login_vulnerable(bd, payload)), 0, "el mal ejemplo deberia ser explotable")
        self.assertIsNone(buscar_usuario_activo(bd, payload))
        self.assertIsNone(buscar_usuario_activo(bd, "x'; DROP TABLE usuario;--"))
        self.assertEqual(bd.escalar("SELECT COUNT(*) FROM usuario"), 2)
        bd.cerrar()
        r = self.ingresar(payload, "cualquiera")                                      # lo mismo, pero por el formulario real
        self.assertEqual(r.status_code, 401)
        r = self.ingresar("duena@rgbeauty.test' --", "cualquiera")
        self.assertEqual(r.status_code, 401)

    def test_PS02_claves_con_hash_salado_y_verificable(self):
        self.assertEqual(ITERACIONES_REALES, 600_000)
        h1, h2 = hashear_password("Clave-Segura-2026", iteraciones=ITERACIONES_REALES), hashear_password("Clave-Segura-2026")
        self.assertNotIn("Clave-Segura-2026", h1)
        self.assertNotEqual(h1, h2)
        self.assertTrue(verificar_password("Clave-Segura-2026", h1))
        self.assertFalse(verificar_password("otra", h1))
        bd = self.bd()
        almacenado = bd.escalar("SELECT password_hash FROM usuario WHERE id_usuario = 1")
        bd.cerrar()
        self.assertTrue(almacenado.startswith("pbkdf2_sha256$"))
        self.assertNotIn(CLAVE_DUENA, almacenado)

    def test_PS03_bloqueo_tras_5_intentos_y_mensaje_generico(self):
        for _ in range(5):
            r = self.ingresar("asistente@rgbeauty.test", "mala")
        self.assertIn("no coinciden", self.texto(r))
        r = self.ingresar("asistente@rgbeauty.test", CLAVE_ASISTENTE)                  # clave correcta, pero bloqueada
        self.assertEqual(r.status_code, 401)
        self.assertIn("bloqueada", self.texto(r))
        self.reloj.avanzar(16 * 60)
        self.assertEqual(self.ingresar("asistente@rgbeauty.test", CLAVE_ASISTENTE).status_code, 302)
        c = self.app.test_client()
        self.assertIn("no coinciden", self.texto(self.ingresar("no-existe@x.cl", "x", c)))
        self.assertEqual(len(self.auditoria("LOGIN_BLOQUEADO")), 1)
        self.assertGreaterEqual(len(self.auditoria("LOGIN_FALLIDO")), 6)

    def test_PS04_contenido_editable_no_puede_inyectar_scripts(self):
        d = self.cliente_como("duena@rgbeauty.test", CLAVE_DUENA)
        malo = '<h2>Oferta</h2><script>document.location="http://x"</script><a href="javascript:steal()">ver</a><img src=x onerror=alert(1)>'
        self.post("/admin/paginas/nueva", {"titulo": "Oferta peligrosa", "texto": malo}, c=d)
        bd = self.bd()
        idp = bd.escalar("SELECT id_pagina FROM pagina WHERE slug = 'oferta-peligrosa'")
        bd.cerrar()
        self.post(f"/admin/paginas/{idp}/estado", {"nuevo": "EN_REVISION"}, c=d)
        self.post(f"/admin/paginas/{idp}/estado", {"nuevo": "PUBLICADA"}, c=d)
        t = self.texto(self.cliente.get("/p/oferta-peligrosa"))
        for prohibido in ("<script", "javascript:", "onerror", "<img"):
            self.assertNotIn(prohibido, t)
        self.assertIn("<h2>Oferta</h2>", t)
        r = self.post("/admin/paginas/nueva", {"titulo": "<script>x</script>", "texto": "ok"}, c=d)   # el titulo se rechaza
        self.assertEqual(r.status_code, 422)

    def test_PS05_asistente_no_escala_privilegios_ni_ve_borradores_publicamente(self):
        bd = self.bd()
        from app.servicios import permisos_de
        self.assertEqual(permisos_de(bd, 2), {"CONTENIDO_EDITAR", "PRODUCTO_EDITAR", "AGENDA_VER"})
        self.assertEqual(len(permisos_de(bd, 1)), 7)
        bd.ejecutar("UPDATE usuario SET activo = 0 WHERE id_usuario = 2")
        self.assertEqual(permisos_de(bd, 2), set())                                    # desactivada: sin permisos
        bd.commit()
        bd.cerrar()
        for ruta in ("/p/resultados", "/p/ofertas-de-primavera"):
            self.assertEqual(self.cliente.get(ruta).status_code, 404)
        for ruta in ("/admin/usuarios", "/admin/paginas", "/admin/auditoria", "/admin/productos", "/admin/modulos"):
            self.assertEqual(self.cliente.get(ruta).status_code, 302)                  # sin sesion: al ingreso
            self.assertIn("/admin/ingresar", self.cliente.get(ruta).headers["Location"])

    def test_PS06_recuperacion_de_contrasena_segura(self):
        bd = self.bd()
        m1, t1 = solicitar_recuperacion(bd, "asistente@rgbeauty.test", FIJO)
        m2, t2 = solicitar_recuperacion(bd, "no-existe@x.cl", FIJO)
        self.assertEqual(m1, m2)
        self.assertIsNotNone(t1)
        self.assertIsNone(t2)                                                          # el mensaje no revela si la cuenta existe
        guardado = bd.escalar("SELECT hash_token FROM token_recuperacion ORDER BY id_token DESC LIMIT 1")
        self.assertNotEqual(guardado, t1)                                              # solo se guarda el hash
        self.assertFalse(usar_token(bd, t1, "123", FIJO + timedelta(minutes=5))[0])    # clave debil
        self.assertTrue(usar_token(bd, t1, "Nueva-Clave-2026x", FIJO + timedelta(minutes=5))[0])
        self.assertFalse(usar_token(bd, t1, "Otra-Clave-2026x", FIJO + timedelta(minutes=6))[0])   # un solo uso
        _, t3 = solicitar_recuperacion(bd, "asistente@rgbeauty.test", FIJO)
        self.assertFalse(usar_token(bd, t3, "Nueva-Clave-2026y", FIJO + timedelta(minutes=31))[0])  # expirado
        bd.commit()
        bd.cerrar()
        r1 = self.post("/admin/recuperar", {"correo": "duena@rgbeauty.test"})
        r2 = self.post("/admin/recuperar", {"correo": "nadie@rgbeauty.test"})
        self.assertEqual(self.texto(r1).count("Si el correo existe"), self.texto(r2).count("Si el correo existe"))
        self.assertEqual(self.texto(r1).replace(self.csrf(), ""), self.texto(r2).replace(self.csrf(), "").replace("nadie@", "duena@"))

    def test_PS08_csrf_y_cabeceras_de_seguridad(self):
        r = self.cliente.post("/carrito/agregar", data={"id": 1, "cantidad": 1})       # POST sin token
        self.assertEqual(r.status_code, 400)
        r = self.cliente.post("/carrito/agregar", data={"id": 1, "cantidad": 1, "csrf_token": "falso"})
        self.assertEqual(r.status_code, 400)
        r = self.cliente.post("/admin/ingresar", data={"correo": "duena@rgbeauty.test", "clave": CLAVE_DUENA})
        self.assertEqual(r.status_code, 400)                                           # ni siquiera el login sin token
        self.assertEqual(len(self.sim.pedidos), 0)
        h = self.cliente.get("/").headers
        for k in ("Content-Security-Policy", "X-Content-Type-Options", "X-Frame-Options", "Referrer-Policy", "Permissions-Policy"):
            self.assertIn(k, h, k)
        self.assertEqual(h["X-Frame-Options"], "DENY")
        self.assertIn("frame-ancestors 'none'", h["Content-Security-Policy"])
        self.assertIn("no-store", self.cliente.get("/admin/ingresar").headers["Cache-Control"])

    def test_PS09_restauracion_de_respaldo_en_base_vacia(self):
        from scripts.respaldar import respaldar_sqlite, restaurar_sqlite
        destino = os.path.join(self.dir, "respaldo.db")
        respaldar_sqlite(self.url_bd.replace("sqlite:///", ""), destino)
        vacia = os.path.join(self.dir, "restaurada.db")
        restaurar_sqlite(destino, vacia)
        origen, nueva = sqlite3.connect(self.url_bd.replace("sqlite:///", "")), sqlite3.connect(vacia)
        for tabla in ("usuario", "rol", "permiso", "pagina", "bloque_pagina", "modulo_externo", "auditoria"):
            self.assertEqual(origen.execute(f"SELECT COUNT(*) FROM {tabla}").fetchone(), nueva.execute(f"SELECT COUNT(*) FROM {tabla}").fetchone(), tabla)
        self.assertEqual(nueva.execute("PRAGMA integrity_check").fetchone()[0], "ok")
        origen.close(); nueva.close()

    def test_PS10_cookie_de_sesion_con_atributos_seguros(self):
        r = self.post("/admin/ingresar", {"correo": "duena@rgbeauty.test", "clave": CLAVE_DUENA}, c=self.app.test_client())
        sc = " ".join(v for k, v in r.headers if k.lower() == "set-cookie")
        self.assertIn("HttpOnly", sc)
        self.assertIn("SameSite=Lax", sc)
        self.assertEqual(self.app.config["PERMANENT_SESSION_LIFETIME"], timedelta(minutes=30))

    def test_PS11_errores_sin_datos_tecnicos(self):
        r = self.cliente.get("/ruta-que-no-existe")
        self.assertEqual(r.status_code, 404)
        t = self.texto(r)
        for tecnico in ("Traceback", "sqlite", "File \"", "werkzeug"):
            self.assertNotIn(tecnico, t)
        r = self.cliente.get("/pedido/9999")
        self.assertEqual(r.status_code, 404)
        r = self.cliente.post("/catalogo", data={})
        self.assertIn(r.status_code, (400, 405))

    def test_PS12_sesion_de_una_cuenta_desactivada_deja_de_servir(self):
        a = self.cliente_como("asistente@rgbeauty.test", CLAVE_ASISTENTE)
        self.assertEqual(a.get("/admin/").status_code, 200)
        d = self.cliente_como("duena@rgbeauty.test", CLAVE_DUENA)
        self.post("/admin/usuarios/2/estado", {"activo": "0"}, c=d)
        r = a.get("/admin/")
        self.assertEqual(r.status_code, 302)
        self.assertIn("/admin/ingresar", r.headers["Location"])

    def test_PS13_un_pedido_solo_lo_ve_quien_lo_hizo(self):
        self.post("/carrito/agregar", {"id": 1, "cantidad": 1})
        self.post("/carrito/pagar", {"nombre": "Maria Perez", "rut": "12.345.678-5", "correo": "m@c.cl", "telefono": "911111111"})
        self.assertEqual(self.cliente.get("/pedido/1").status_code, 200)
        otra = self.app.test_client()
        self.assertEqual(otra.get("/pedido/1").status_code, 404)

    def test_PS14_el_precio_enviado_por_el_navegador_se_ignora_en_la_compra(self):
        self.post("/carrito/agregar", {"id": 1, "cantidad": 1})
        self.post("/carrito/pagar", {"nombre": "Maria Perez", "rut": "12.345.678-5", "correo": "m@c.cl", "telefono": "911111111",
                                      "precio": "1", "total": "1"})
        self.assertEqual(self.sim.pedidos[1]["total"], 49990)
        self.assertNotIn("precio", str(self.sim.pedidos[1]["items"]))

    def test_PS15_la_subida_de_fotos_rechaza_archivos_peligrosos_y_exige_permiso(self):
        carpeta = self.app.config["FOTOS_DIR"]
        PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 32

        def subir(c, id_p, contenido, nombre="foto.png"):
            return self.post(f"/admin/productos/{id_p}/foto", {"foto": (io.BytesIO(contenido), nombre)}, c=c, content_type="multipart/form-data")

        def sigue_vacia():
            return not os.path.exists(carpeta) or os.listdir(carpeta) == []
        # sin sesion: se redirige al ingreso y no se guarda nada
        self.assertEqual(subir(self.cliente, 1, PNG).status_code, 302)
        self.assertTrue(sigue_vacia())
        duena = self.cliente_como("duena@rgbeauty.test", CLAVE_DUENA)
        # un script con extension de imagen se rechaza por su contenido, no por su nombre
        r = subir(duena, 1, b"<?php system($_GET['c']); ?>", "foto.png")
        self.assertIn("no es una imagen válida", self.texto(duena.get(r.headers["Location"])))
        self.assertTrue(sigue_vacia())
        self.assertEqual(len(self.auditoria("FOTO_RECHAZADA")), 1)
        # una imagen valida con nombre malicioso se guarda con el nombre que decide el servidor
        subir(duena, 1, PNG, "../../../etc/passwd.png")
        self.assertEqual(os.listdir(carpeta), ["1.png"])
        # limite de tamano: 2 MB + 1 byte se explica; mucho mas grande se corta con 413
        grande = PNG + b"\x00" * (2 * 1024 * 1024)
        self.assertIn("pesa más de 2 MB", self.texto(duena.get(subir(duena, 2, grande).headers["Location"])))
        self.assertEqual(subir(duena, 2, PNG + b"\x00" * (3 * 1024 * 1024)).status_code, 413)
        self.assertEqual(os.listdir(carpeta), ["1.png"])
        # producto inexistente, formulario sin archivo y ventas caido
        self.assertIn("no existe", self.texto(duena.get(subir(duena, 99, PNG).headers["Location"])))
        self.assertIn("Elige una foto", self.texto(duena.get(self.post("/admin/productos/1/foto", c=duena).headers["Location"])))
        self.modo("ventas", "500")
        self.assertIn("no responde", self.texto(duena.get(subir(duena, 3, PNG).headers["Location"])))
        self.modo("ventas", "ok")
        self.assertEqual(os.listdir(carpeta), ["1.png"])
        # solo se sirven nombres <id>.<ext>; nada de rutas ni otras extensiones
        for malo in ("/fotos/..%2Fapp%2Fconfig.py", "/fotos/1.php", "/fotos/1.png.php", "/fotos/.1.tmp", "/fotos/abc.png"):
            self.assertEqual(self.cliente.get(malo).status_code, 404, malo)
        # CSRF tambien protege la subida
        self.assertEqual(duena.post("/admin/productos/1/foto", data={"foto": (io.BytesIO(PNG), "a.png")}, content_type="multipart/form-data").status_code, 400)
