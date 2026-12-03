import unittest
from datetime import datetime, timedelta

from app.gateway import estado_stock, preparar_items
from app.reglas import (ReglaNegocioError, permiso_requerido, sanitizar_html, slugify, validar_correo, validar_cantidad,
                        validar_password, validar_rut, validar_telefono_cl)
from app.seguridad import TokenInvalido, emitir_token_servicio, verificar_token_servicio

from .base import FIJO, SECRETO


class Unitarias(unittest.TestCase):
    def test_PU01_validaciones_de_rut_telefono_y_correo(self):
        for ok in ("11.111.111-1", "12.345.678-5", "9.876.543-3", "123456785"):
            self.assertTrue(validar_rut(ok), ok)
        for mal in ("12.345.678-9", "1-9", "abc", "", None, "12.345.678-5; DROP TABLE"):
            self.assertFalse(validar_rut(mal), str(mal))
        for ok in ("+56911111111", "911111111", "+56 9 1111 1111"):
            self.assertTrue(validar_telefono_cl(ok), ok)
        for mal in ("12345", "+5622233444", "811111111", "", None):
            self.assertFalse(validar_telefono_cl(mal), str(mal))
        for ok in ("a@b.cl", "ana.munoz@correo.test"):
            self.assertTrue(validar_correo(ok))
        for mal in ("sin-arroba", "a@b", "a b@c.cl", "", None, "x" * 120 + "@a.cl"):
            self.assertFalse(validar_correo(mal), str(mal))

    def test_PU02_politica_de_contrasenas(self):
        self.assertEqual(validar_password("Tarde-Lluviosa-84", "ana@x.cl"), [])
        self.assertIn("minimo 10 caracteres", validar_password("Ab1", ""))
        self.assertIn("debe combinar letras y numeros", validar_password("sololetrasaqui", ""))
        self.assertIn("clave demasiado comun", validar_password("password123", ""))
        self.assertIn("no debe contener el correo", validar_password("asistente2026!", "asistente@rgbeauty.test"))

    def test_PU03_sanitizacion_de_contenido_y_slug(self):
        self.assertEqual(sanitizar_html('<p onclick="x()">Hola</p><script>alert(1)</script>'), "<p>Hola</p>")
        self.assertEqual(sanitizar_html('<a href="javascript:alert(1)">x</a>'), "<a>x</a>")
        self.assertEqual(sanitizar_html("<img src=x onerror=alert(1)>"), "")
        self.assertEqual(sanitizar_html("<b>ok</b> &amp; <i>bien</i>"), "<b>ok</b> &amp; <i>bien</i>")
        self.assertIn('rel="noopener noreferrer"', sanitizar_html('<a href="https://rgbeauty.test">sitio</a>'))
        self.assertEqual(slugify("Ofertas de Primavera 2026!"), "ofertas-de-primavera-2026")
        self.assertEqual(slugify("Niñas & Más"), "ninas-mas")

    def test_PU05_transiciones_de_estado_de_pagina(self):
        self.assertEqual(permiso_requerido("BORRADOR", "EN_REVISION"), "CONTENIDO_EDITAR")
        self.assertEqual(permiso_requerido("EN_REVISION", "PUBLICADA"), "CONTENIDO_PUBLICAR")
        for a, n in [("BORRADOR", "PUBLICADA"), ("PUBLICADA", "EN_REVISION"), ("BORRADOR", "BORRADOR")]:
            with self.assertRaises(ReglaNegocioError):
                permiso_requerido(a, n)

    def test_PU06_token_de_servicio_firmado_con_expiracion(self):
        t = emitir_token_servicio("u1", "CLIENTE", SECRETO, FIJO)
        self.assertEqual(verificar_token_servicio(t, SECRETO, FIJO), {"sub": "u1", "rol": "CLIENTE"})
        with self.assertRaises(TokenInvalido):
            verificar_token_servicio(t, "otro-secreto", FIJO)
        with self.assertRaises(TokenInvalido):
            verificar_token_servicio(t.replace("CLIENTE", "DUENA"), SECRETO, FIJO)          # rol alterado
        with self.assertRaises(TokenInvalido):
            verificar_token_servicio(t, SECRETO, FIJO + timedelta(seconds=61))              # expirado
        with self.assertRaises(TokenInvalido):
            verificar_token_servicio("basura", SECRETO, FIJO)

    def test_PU07_cantidades_del_carrito_y_descarte_de_precios(self):
        self.assertEqual(validar_cantidad("3"), 3)
        for mal in ("0", "11", "-1", "abc", "", None, "2.5"):
            with self.assertRaises(ReglaNegocioError):
                validar_cantidad(mal)
        items = preparar_items([{"id": "1", "cantidad": "2", "precio": 1, "total": 0}])
        self.assertEqual(items, [{"id": 1, "cantidad": 2}])                                  # el precio del navegador se descarta
        for malo in ([], [{"id": "x", "cantidad": 1}], [{"cantidad": 1}], [{"id": 1, "cantidad": 99}]):
            with self.assertRaises(ReglaNegocioError):
                preparar_items(malo)

    def test_PU08_estado_de_stock_en_los_limites(self):
        self.assertEqual([estado_stock(n) for n in (0, 1, 3, 4, None)], ["AGOTADO", "POCAS", "POCAS", "DISPONIBLE", "DESCONOCIDO"])
