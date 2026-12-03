"""Pruebas funcionales: recorridos completos por la interfaz web (clienta y administracion)."""
import io
import re
import threading

from .base import CLAVE_ASISTENTE, CLAVE_DUENA, Entorno

DATOS_OK = {"nombre": "Maria Perez Soto", "rut": "12.345.678-5", "correo": "maria@correo.test", "telefono": "+56 9 1111 1111"}


class FuncionalPublico(Entorno):
    def agregar(self, id_p=1, cant=2, c=None):
        return self.post("/carrito/agregar", {"id": id_p, "cantidad": cant}, c=c)

    def test_PF01_catalogo_muestra_stock_combinando_ventas_e_inventario(self):
        t = self.texto(self.cliente.get("/catalogo"))
        for nombre in ("Good To Glow Duo Light", "Voluminizador de Raíces", "Oxidante en crema"):
            self.assertIn(nombre, t)
        self.assertIn("Disponible", t)
        self.assertIn("Quedan 3", t)                       # voluminizador: 3 -> quedan pocas
        self.assertIn("Agotado", t)                        # oxidante: 0
        self.assertIn('disabled aria-disabled="true">Agotado', t)   # boton del agotado deshabilitado

    def test_PF02_compra_completa_el_total_lo_calcula_el_modulo_de_ventas(self):
        self.agregar(1, 2)
        r = self.post("/carrito/pagar", DATOS_OK)
        self.assertEqual(r.status_code, 302)
        self.assertRegex(r.headers["Location"], r"/pedido/1$")
        t = self.texto(self.cliente.get("/pedido/1"))
        self.assertIn("Registramos tu pedido N.º 1", t)
        self.assertIn("$99.980", t)                        # 2 x 49.990 calculado por ventas
        self.assertEqual(self.sim.productos[1]["stock"], 6)  # ventas descuenta el stock
        self.assertEqual(self.sim.pedidos[1]["cliente"]["correo"], "maria@correo.test")

    def test_PF03_datos_invalidos_muestran_mensajes_y_no_crean_pedido(self):
        self.agregar(1, 1)
        malo = {"nombre": "A", "rut": "12.345.678-9", "correo": "sin-arroba", "telefono": "123"}
        r = self.post("/carrito/pagar", malo)
        self.assertEqual(r.status_code, 422)
        t = self.texto(r)
        for frag in ("Escribe tu nombre completo", "El RUT no es valido", "Escribe un correo valido", "celular chileno"):
            self.assertIn(frag, t)
        self.assertIn("A", self.texto(r))                  # conserva lo escrito
        self.assertEqual(len(self.sim.pedidos), 0)

    def test_PF04_doble_envio_no_duplica_el_pedido(self):
        self.agregar(1, 1)
        r1 = self.post("/carrito/pagar", DATOS_OK)
        r2 = self.post("/carrito/pagar", DATOS_OK)         # el mismo formulario enviado otra vez
        self.assertEqual(r1.headers["Location"], r2.headers["Location"])
        self.assertEqual(len(self.sim.pedidos), 1)
        self.assertEqual(self.sim.productos[1]["stock"], 7)

    def test_PF05_envios_simultaneos_con_la_misma_sesion_crean_un_solo_pedido(self):
        self.agregar(1, 1)
        csrf = self.csrf()
        with self.cliente.session_transaction() as s:
            copia = dict(s)
        resultados = []

        def enviar():
            c = self.app.test_client()
            with c.session_transaction() as s:
                s.update(copia)
            resultados.append(c.post("/carrito/pagar", data={**DATOS_OK, "csrf_token": csrf}).status_code)
        hilos = [threading.Thread(target=enviar) for _ in range(5)]
        [h.start() for h in hilos]
        [h.join() for h in hilos]
        self.assertEqual(resultados, [302] * 5)
        self.assertEqual(len(self.sim.pedidos), 1, "las 5 solicitudes simultaneas deben terminar en un solo pedido")

    def test_PF06_producto_agotado_y_limites_de_cantidad(self):
        r = self.agregar(4, 1)                              # agotado
        self.assertIn("agotado", self.texto(self.cliente.get(r.headers["Location"])))
        self.assertEqual(self.cliente.get("/carrito").status_code, 200)
        self.assertIn("Tu carrito está vacío", self.texto(self.cliente.get("/carrito")))
        self.agregar(2, 4)                                  # voluminizador: solo hay 3
        self.assertIn("Solo puedes llevar hasta 3", self.texto(self.cliente.get("/catalogo")))
        self.agregar(1, 11)                                 # cantidad fuera de rango
        self.assertIn("entre 1 y 10", self.texto(self.cliente.get("/catalogo")))

    def test_PF07_compra_con_stock_agotado_en_el_momento_del_pago(self):
        self.agregar(2, 3)
        self.sim.productos[2]["stock"] = 1                  # alguien mas compro mientras tanto
        r = self.post("/carrito/pagar", DATOS_OK)
        t = self.texto(self.cliente.get(r.headers["Location"]))
        self.assertIn("stock insuficiente", t)
        self.assertEqual(len(self.sim.pedidos), 0)
        self.assertIn("Voluminizador de Raíces", t)         # el carrito se mantiene

    def test_PF08_reservar_hora_con_citas_disponible_y_con_citas_caido(self):
        t = self.texto(self.cliente.get("/reservar?servicio=1&fecha=" + self.reloj().date().isoformat()))
        self.assertIn("10:00", t)
        self.assertIn("Francisca", t)
        self.modo("citas", "lento")
        r = self.cliente.get("/reservar?servicio=1&fecha=" + self.reloj().date().isoformat())
        t = self.texto(r)
        self.assertIn("Reservar hora no esta disponible por ahora", t)
        self.assertIn("+56 9 7630 4273", t)                 # alternativa por WhatsApp
        self.assertEqual(self.cliente.get("/catalogo").status_code, 200)   # el resto del sitio sigue
        self.assertIn("Good To Glow Duo Light", self.texto(self.cliente.get("/catalogo")))

    def test_PF09_validacion_de_servicio_y_fecha_en_reservas(self):
        t = self.texto(self.cliente.get("/reservar?servicio=99&fecha=2026-12-01"))
        self.assertIn("Elige uno de los servicios", t)
        t = self.texto(self.cliente.get("/reservar?servicio=1&fecha=2030-01-01"))
        self.assertIn("proximos 60 dias", t)
        t = self.texto(self.cliente.get("/reservar?servicio=1&fecha=no-es-fecha"))
        self.assertIn("fecha con formato valido", t)

    def test_PF10_catalogo_con_ventas_caido_muestra_aviso_y_el_inicio_sigue(self):
        self.modo("ventas", "500")
        t = self.texto(self.cliente.get("/catalogo"))
        self.assertIn("catálogo no está disponible", t)
        self.assertEqual(self.cliente.get("/").status_code, 200)

    def test_PF11_inventario_caido_muestra_productos_sin_cantidad_exacta(self):
        self.modo("inventario", "500")
        t = self.texto(self.cliente.get("/catalogo"))
        self.assertIn("Good To Glow Duo Light", t)
        self.assertIn("No pudimos confirmar el stock exacto", t)

    def test_PF19_cada_producto_muestra_su_imagen_y_una_foto_real_tiene_prioridad(self):
        import os
        import re
        html = self.texto(self.cliente.get("/catalogo"))
        imgs = re.findall(r'<img src="(/static/img/productos/[^"]+)" alt="([^"]+)"', html)
        self.assertEqual(len(imgs), 6)
        self.assertEqual(len({src for src, _ in imgs}), 6)                       # una imagen distinta por producto
        tipos = []
        for src, alt in imgs:
            r = self.cliente.get(src)
            self.assertEqual(r.status_code, 200, src)
            tipos.append(r.headers["Content-Type"])
            self.assertTrue(alt)                                                  # texto alternativo con el nombre
        self.assertEqual(sum(t == "image/png" for t in tipos), 3)                # productos 1 a 3: fotos reales
        self.assertEqual(sum("svg" in t for t in tipos), 3)                      # productos 4 a 6: ilustracion propia
        carpeta = os.path.join(self.app.static_folder, "img", "productos")
        foto = os.path.join(carpeta, "4.jpg")
        try:
            open(foto, "wb").write(b"\xff\xd8\xff\xd9")                          # una "foto real" de prueba junto a la ilustracion
            self.assertIn("/static/img/productos/4.jpg", self.texto(self.cliente.get("/catalogo")))
        finally:
            os.remove(foto)
        self.assertIn("/static/img/productos/4.svg", self.texto(self.cliente.get("/catalogo")))

    def test_PF21_categorias_ofertas_y_campos_opcionales_del_contrato(self):
        t = self.texto(self.cliente.get("/catalogo?cat=accesorios"))
        self.assertIn("Cepillo Desenredante", t)
        self.assertNotIn("Voluminizador", t)
        self.assertIn("Oxidante en crema", self.texto(self.cliente.get("/catalogo?cat=profesionales")))
        self.assertIn("Voluminizador", self.texto(self.cliente.get("/catalogo?cat=inexistente")))   # categoria desconocida: se muestra todo
        inicio = self.texto(self.cliente.get("/"))
        self.assertIn("¡Oferta!", inicio)
        self.assertIn("$52.990", inicio)                                          # precio anterior tachado
        self.sim.productos[1]["precio_antes"] = 100                               # un "antes" menor que el precio no es una oferta
        self.assertNotIn("$100", self.texto(self.cliente.get("/catalogo?cat=productos")))
        for k in ("marca", "categoria", "precio_antes"):                          # el modulo real de ventas puede no enviarlos
            self.sim.productos[2].pop(k, None)
        r = self.cliente.get("/catalogo?cat=productos")
        self.assertEqual(r.status_code, 200)
        self.assertIn("Voluminizador de Raíces", self.texto(r))

    def test_PF22_servicios_contacto_y_datos_del_negocio(self):
        t = self.texto(self.cliente.get("/servicios"))
        for frag in ("Corte y peinado", "Coloración", "Tratamiento capilar", "Martes a sábado", "https://wa.me/56976304273",
                     "https://www.instagram.com/rgbeautystudio_/", "+56 9 7630 4273"):
            self.assertIn(frag, t)
        self.assertIn("/reservar?servicio=2", t)
        self.assertIn("wa-flotante", self.texto(self.cliente.get("/")))             # boton de WhatsApp en todas las paginas

    def test_PF24_todos_los_enlaces_e_imagenes_internos_responden(self):
        import re
        self.post("/carrito/agregar", {"id": 1, "cantidad": 1})
        fecha = self.reloj().date().isoformat()
        paginas = ["/", "/servicios", "/catalogo", "/catalogo?cat=productos", "/catalogo?cat=profesionales", "/catalogo?cat=accesorios",
                   f"/reservar?servicio=1&fecha={fecha}", "/carrito", "/admin/ingresar", "/p/inicio"]
        vistos = set()
        for ruta in paginas:
            r = self.cliente.get(ruta)
            self.assertEqual(r.status_code, 200, ruta)
            for destino in re.findall(r'(?:href|src)="(/[^"#]*)"', self.texto(r)):
                destino = destino.replace("&amp;", "&")
                if destino in vistos:
                    continue
                vistos.add(destino)
                self.assertEqual(self.cliente.get(destino).status_code, 200, f"{ruta} apunta a {destino}")
        self.assertGreater(len(vistos), 20)

    def test_PF20_la_portada_muestra_destacados_y_sigue_funcionando_sin_ventas(self):
        t = self.texto(self.cliente.get("/"))
        self.assertIn("Productos destacados", t)
        self.assertNotIn("Oxidante en crema", t)                              # agotado: no se destaca
        self.assertIn("Good To Glow Duo Light", t)
        self.assertIn("Corte y peinado", t)                              # servicios
        self.modo("ventas", "500")
        r = self.cliente.get("/")
        self.assertEqual(r.status_code, 200)
        self.assertNotIn("Productos destacados", self.texto(r))                   # sin ventas se omite la seccion
        self.assertIn("Servicios de peluquería", self.texto(r))


class FuncionalAdmin(Entorno):
    def test_PF12_flujo_de_publicacion_asistente_envia_duena_publica(self):
        asistente = self.cliente_como("asistente@rgbeauty.test", CLAVE_ASISTENTE)
        duena = self.cliente_como("duena@rgbeauty.test", CLAVE_DUENA)
        self.assertEqual(self.cliente.get("/p/ofertas-de-primavera").status_code, 404)    # en revision: no es publica
        r = self.post("/admin/paginas/nueva", {"titulo": "Pack de invierno", "texto": "<p>Cuidado de la piel en invierno.</p>"}, c=asistente)
        self.assertEqual(r.status_code, 302)
        bd = self.bd()
        idp = bd.escalar("SELECT id_pagina FROM pagina WHERE slug = 'pack-de-invierno'")
        bd.cerrar()
        self.post(f"/admin/paginas/{idp}/estado", {"nuevo": "EN_REVISION"}, c=asistente)
        self.assertEqual(self.cliente.get("/p/pack-de-invierno").status_code, 404)
        self.post(f"/admin/paginas/{idp}/estado", {"nuevo": "PUBLICADA"}, c=duena)
        pub = self.cliente.get("/p/pack-de-invierno")
        self.assertEqual(pub.status_code, 200)
        self.assertIn("Cuidado de la piel en invierno", self.texto(pub))
        acciones = [a["accion"] for a in self.auditoria()]
        for esperado in ("CREAR_PAGINA", "PAGINA_EN_REVISION", "PAGINA_PUBLICADA"):
            self.assertIn(esperado, acciones)

    def test_PF13_la_asistente_no_publica_no_gestiona_usuarios_ni_cambia_precios(self):
        a = self.cliente_como("asistente@rgbeauty.test", CLAVE_ASISTENTE)
        self.assertEqual(self.post("/admin/paginas/3/estado", {"nuevo": "PUBLICADA"}, c=a).status_code, 403)
        self.assertEqual(a.get("/admin/usuarios").status_code, 403)
        self.assertEqual(a.get("/admin/auditoria").status_code, 403)
        r = self.post("/admin/productos/1", {"precio": "100"}, c=a)
        self.assertEqual(r.status_code, 403)
        self.assertEqual(self.sim.productos[1]["precio"], 49990)              # el precio no cambio
        t = self.texto(a.get("/admin/productos"))
        self.assertIn("Solo la dueña puede cambiar precios", t)               # el campo aparece bloqueado con su motivo
        denegados = self.auditoria("ACCESO_DENEGADO")
        self.assertGreaterEqual(len(denegados), 4)

    def test_PF14_duena_cambia_precio_y_asistente_edita_descripcion(self):
        d = self.cliente_como("duena@rgbeauty.test", CLAVE_DUENA)
        self.post("/admin/productos/1", {"precio": "13500"}, c=d)
        self.assertEqual(self.sim.productos[1]["precio"], 13500)
        a = self.cliente_como("asistente@rgbeauty.test", CLAVE_ASISTENTE)
        self.post("/admin/productos/1", {"descripcion": "Nueva descripcion <script>x()</script>"}, c=a)
        self.assertEqual(self.sim.productos[1]["descripcion"], "Nueva descripcion")      # sanitizada
        self.assertEqual(self.sim.productos[1]["precio"], 13500)
        acciones = [x["accion"] for x in self.auditoria()]
        self.assertIn("CAMBIO_PRECIO", acciones)
        self.assertIn("EDITAR_PRODUCTO", acciones)
        self.post("/admin/productos/1", {"precio": "50"}, c=d)                            # fuera de rango
        self.assertEqual(self.sim.productos[1]["precio"], 13500)

    def test_PF15_invitacion_de_usuario_la_persona_elige_su_clave_e_ingresa(self):
        d = self.cliente_como("duena@rgbeauty.test", CLAVE_DUENA)
        self.post("/admin/usuarios/nuevo", {"correo": "nueva@rgbeauty.test", "nombres": "Lucia", "apellidos": "Diaz", "rol": "ASISTENTE"}, c=d)
        log = open(self.app.config["CORREOS_LOG"], encoding="utf-8").read()
        enlace = re.search(r"enlace: http://localhost(/admin/recuperar/\S+)", log).group(1)
        self.assertEqual(self.cliente.get(enlace).status_code, 200)
        r = self.post(enlace, {"clave": "123", "repetida": "123"})
        self.assertEqual(r.status_code, 422)                                              # clave debil
        r = self.post(enlace, {"clave": "Lucia-Elige-2026ab", "repetida": "Lucia-Elige-2026ab"})
        self.assertEqual(r.status_code, 302)
        self.assertEqual(self.cliente.get(enlace).status_code, 410)                       # un solo uso
        c2 = self.app.test_client()
        self.assertEqual(self.ingresar("nueva@rgbeauty.test", "Lucia-Elige-2026ab", c2).status_code, 302)

    def test_PF16_reglas_de_usuarios_ultima_duena_y_autodesactivacion(self):
        d = self.cliente_como("duena@rgbeauty.test", CLAVE_DUENA)
        self.post("/admin/usuarios/1/estado", {"activo": "0"}, c=d)                       # ella misma
        self.post("/admin/usuarios/1/rol", {"rol": "ASISTENTE"}, c=d)                     # quedaria sin duenas
        bd = self.bd()
        self.assertEqual(bd.escalar("SELECT activo FROM usuario WHERE id_usuario = 1"), 1)
        self.assertEqual(bd.escalar("SELECT r.nombre FROM usuario_rol ur JOIN rol r ON r.id_rol = ur.id_rol WHERE ur.id_usuario = 1"), "DUENA")
        bd.cerrar()
        r = self.post("/admin/usuarios/nuevo", {"correo": "duena@rgbeauty.test", "nombres": "Xavier", "apellidos": "Yanez", "rol": "ASISTENTE"}, c=d)
        self.assertIn("Ya existe un usuario", self.texto(d.get("/admin/usuarios")))

    def test_PF17_edicion_de_paginas_validaciones_y_pagina_publicada_no_editable(self):
        d = self.cliente_como("duena@rgbeauty.test", CLAVE_DUENA)
        r = self.post("/admin/paginas/nueva", {"titulo": "ab", "texto": "x"}, c=d)
        self.assertEqual(r.status_code, 422)
        self.assertIn("entre 3 y 120", self.texto(r))
        r = self.post("/admin/paginas/nueva", {"titulo": "Titulo valido", "texto": "   "}, c=d)
        self.assertEqual(r.status_code, 422)
        bd = self.bd()
        self.assertIsNone(bd.uno("SELECT 1 AS x FROM pagina WHERE slug = 'titulo-valido'"))   # nada a medias
        bd.cerrar()
        r = self.post("/admin/paginas/1", {"titulo": "Cambio", "texto": "<p>x</p>"}, c=d)     # publicada
        self.assertEqual(r.status_code, 422)
        self.assertIn("despublicarla", self.texto(r))

    def test_PF18_modulos_verificar_conexion_y_estado(self):
        d = self.cliente_como("duena@rgbeauty.test", CLAVE_DUENA)
        self.modo("citas", "500")
        self.post("/admin/modulos/verificar", c=d)
        bd = self.bd()
        estados = {f["nombre"]: f["estado"] for f in bd.todos("SELECT nombre, estado FROM modulo_externo")}
        bd.cerrar()
        self.assertEqual(estados, {"citas": "INACTIVO", "ventas": "ACTIVO", "inventario": "ACTIVO"})
        self.assertIn("citas", self.texto(d.get("/admin/modulos")))

    def test_PF23_la_asistente_sube_y_quita_la_foto_de_un_producto(self):
        import os
        asistente = self.cliente_como("asistente@rgbeauty.test", CLAVE_ASISTENTE)
        png = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64
        r = self.post("/admin/productos/4/foto", {"foto": (io.BytesIO(png), "mi foto.png")}, c=asistente, content_type="multipart/form-data")
        self.assertEqual(r.status_code, 302)
        ruta = os.path.join(self.app.config["FOTOS_DIR"], "4.png")
        self.assertTrue(os.path.exists(ruta))
        t = self.texto(self.cliente.get("/catalogo"))
        self.assertRegex(t, r'<img src="/fotos/4\.png\?v=\d+" alt="Oxidante')            # la foto subida reemplaza a la ilustracion
        rf = self.cliente.get("/fotos/4.png")
        self.assertEqual((rf.status_code, rf.headers["Content-Type"]), (200, "image/png"))
        rf.close()
        self.assertEqual(len(self.auditoria("SUBIR_FOTO")), 1)
        self.post("/admin/productos/4/foto/quitar", c=asistente)
        self.assertFalse(os.path.exists(ruta))
        self.assertIn("/static/img/productos/4.svg", self.texto(self.cliente.get("/catalogo")))
        self.assertEqual(len(self.auditoria("QUITAR_FOTO")), 1)
        self.assertIn("no tiene una foto subida", self.texto(asistente.get(self.post("/admin/productos/4/foto/quitar", c=asistente).headers["Location"])))
