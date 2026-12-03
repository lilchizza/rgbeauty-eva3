"""Integracion: el gateway contra los modulos simulados que hablan HTTP real."""
from app import gateway
from app.gateway import (ClienteModulo, ContratoInvalido, ErrorCliente, ModuloNoDisponible, agregar)
from app.reglas import ReglaNegocioError

from .base import Entorno, SECRETO


class Integracion(Entorno):
    def cliente_modulo(self, nombre, **k):
        bd = self.bd()
        fila = bd.uno("SELECT id_modulo, nombre, base_url, timeout_ms FROM modulo_externo WHERE nombre = ?", (nombre,))
        bd.cerrar()
        return ClienteModulo(fila, k.pop("secreto", SECRETO), reloj=self.reloj, **k)

    def test_PI01_gateway_consulta_y_valida_la_respuesta_del_modulo_de_citas(self):
        c = self.cliente_modulo("citas")
        resp = c.llamar("GET", "/disponibilidad", {"servicio": 1, "fecha": "2026-11-26"})
        self.assertEqual([h["hora"] for h in resp["horarios"]], ["10:00", "11:00", "15:30", "17:00"])
        self.assertEqual(c.bitacora[-1]["resultado"], "OK")

    def test_PI02_modulo_caido_degrada_solo_esa_parte_del_sitio(self):
        self.modo("citas", "lento")
        citas, ventas = self.cliente_modulo("citas"), self.cliente_modulo("ventas")
        res = agregar({"citas": lambda: citas.llamar("GET", "/disponibilidad"), "ventas": lambda: ventas.llamar("GET", "/productos")})
        self.assertEqual(res["citas"]["estado"], "NO_DISPONIBLE")
        self.assertIn("WhatsApp", res["citas"]["mensaje"])
        self.assertEqual(res["ventas"]["estado"], "OK")
        self.assertEqual(len(res["ventas"]["datos"]["items"]), 6)

    def test_PI03_circuit_breaker_abre_no_llama_y_se_recupera(self):
        self.modo("citas", "500")
        c = self.cliente_modulo("citas", reintentos=0)
        for _ in range(3):
            with self.assertRaises(ModuloNoDisponible):
                c.llamar("GET", "/disponibilidad")
        self.assertEqual(c.breaker.estado, "ABIERTO")
        antes = self.sim.llamadas["citas"]
        with self.assertRaises(ModuloNoDisponible):
            c.llamar("GET", "/disponibilidad")
        self.assertEqual(self.sim.llamadas["citas"], antes, "con el circuito abierto no se debe llamar al modulo")
        self.reloj.avanzar(31)
        self.modo("citas", "ok")
        self.assertEqual(len(c.llamar("GET", "/disponibilidad")["horarios"]), 4)
        self.assertEqual(c.breaker.estado, "CERRADO")

    def test_PI04_reintenta_errores_transitorios_pero_no_los_de_cliente(self):
        self.modo("citas", "500")
        c = self.cliente_modulo("citas", reintentos=1)
        with self.assertRaises(ModuloNoDisponible):
            c.llamar("GET", "/disponibilidad")
        self.assertEqual(self.sim.llamadas["citas"], 2)                    # 1 intento + 1 reintento
        self.modo("citas", "ok")
        gateway.BREAKERS.clear()
        c2 = self.cliente_modulo("citas")
        antes = self.sim.llamadas["citas"]
        with self.assertRaises(ErrorCliente):
            c2.llamar("GET", "/ruta-inexistente")
        self.assertEqual(self.sim.llamadas["citas"], antes)                # un 404 no se reintenta (el simulador ni lo cuenta)

    def test_PI05_respuesta_que_viola_el_contrato_se_rechaza_y_se_registra(self):
        self.modo("ventas", "contrato")
        c = self.cliente_modulo("ventas")
        with self.assertRaises(ContratoInvalido):
            c.llamar("GET", "/productos")
        self.assertEqual(c.bitacora[-1]["resultado"], "CONTRATO_INVALIDO")

    def test_PI06_checkout_ignora_precios_del_navegador_y_evita_pedidos_duplicados(self):
        ventas = self.cliente_modulo("ventas")
        items = gateway.preparar_items([{"id": 1, "cantidad": 2, "precio": 1}])
        r1 = ventas.llamar("POST", "/pedidos", cuerpo={"items": items}, idem="idem-1", rol="CLIENTE")
        r2 = ventas.llamar("POST", "/pedidos", cuerpo={"items": items}, idem="idem-1", rol="CLIENTE")
        r3 = ventas.llamar("POST", "/pedidos", cuerpo={"items": items}, idem="idem-1", rol="CLIENTE")
        self.assertEqual(r1["total"], 99980)                               # 2 x 49.990, no 2 x $1
        self.assertEqual(r1, r2)
        self.assertEqual(r1, r3)
        self.assertEqual(len(self.sim.pedidos), 1)
        with self.assertRaises(ReglaNegocioError):
            gateway.preparar_items([{"id": 1, "cantidad": 99}])

    def test_PI07_el_modulo_recibe_la_identidad_firmada_y_rechaza_tokens_falsos(self):
        self.cliente_modulo("ventas").llamar("GET", "/productos", usuario="asistente-2", rol="ASISTENTE")
        self.assertEqual(self.sim.tokens_vistos[-1], {"sub": "asistente-2", "rol": "ASISTENTE"})
        falso = self.cliente_modulo("ventas", secreto="secreto-del-atacante")
        with self.assertRaises(ErrorCliente) as cm:
            falso.llamar("GET", "/productos")
        self.assertEqual(cm.exception.status, 401)

    def test_PI08_acciones_administrativas_quedan_auditadas_incluso_las_rechazadas(self):
        asistente = self.cliente_como("asistente@rgbeauty.test", "Asistente-Prueba-2026x")
        duena = self.cliente_como("duena@rgbeauty.test", "Duena-Prueba-2026x")
        self.post("/admin/paginas/3/estado", {"nuevo": "PUBLICADA"}, c=duena)          # la duena publica la pagina en revision
        r = self.post("/admin/paginas/3/estado", {"nuevo": "BORRADOR"}, c=asistente)   # la asistente intenta despublicar
        self.assertEqual(r.status_code, 403)
        acciones = [a["accion"] for a in self.auditoria()]
        self.assertIn("PAGINA_PUBLICADA", acciones)
        self.assertEqual(acciones[-1], "ACCESO_DENEGADO")
        bd = self.bd()
        self.assertEqual(bd.escalar("SELECT estado FROM pagina WHERE id_pagina = 3"), "PUBLICADA")   # el rechazo no cambio nada
        bd.cerrar()
