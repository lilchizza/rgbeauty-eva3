"""API Gateway del sitio: cliente de modulos con timeout, reintento, circuit breaker, validacion de contrato,
token firmado e idempotencia. Los modulos de citas, ventas e inventario pertenecen a otros equipos."""
import json
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone

from .reglas import ReglaNegocioError, validar_cantidad
from .seguridad import emitir_token_servicio


class ModuloNoDisponible(Exception):
    pass


class ErrorCliente(Exception):
    def __init__(self, mensaje, status=None, cuerpo=None):
        super().__init__(mensaje)
        self.status, self.cuerpo = status, cuerpo


class ContratoInvalido(Exception):
    pass


MENSAJE_DEGRADADO = "Este servicio no esta disponible por ahora. Intenta mas tarde o escribenos por WhatsApp."

# Contrato v1 (propuesta nuestra, por acordar con los otros equipos): campos y tipos que el gateway exige.
CONTRATOS = {
    "ventas": {
        ("GET", "/productos"): {"items": [{"id": int, "nombre": str, "descripcion": str, "precio": int, "stock": int}], "pagina": int},
        ("POST", "/pedidos"): {"id_pedido": int, "total": int, "url_pago": str},
        ("GET", "/pedidos"): {"id_pedido": int, "estado": str, "total": int},
        ("PATCH", "/productos"): {"id": int, "descripcion": str, "precio": int},
    },
    "citas": {("GET", "/disponibilidad"): {"horarios": [{"hora": str, "profesional": str}]}},
    "inventario": {("GET", "/stock"): {"stock": [{"id": int, "disponible": int}]}},
}


def validar_contrato(cuerpo, esquema, ruta="$"):
    if isinstance(esquema, dict):
        if not isinstance(cuerpo, dict):
            raise ContratoInvalido(f"{ruta}: se esperaba objeto")
        for k, sub in esquema.items():
            if k not in cuerpo:
                raise ContratoInvalido(f"{ruta}.{k}: campo faltante")
            validar_contrato(cuerpo[k], sub, f"{ruta}.{k}")
    elif isinstance(esquema, list):
        if not isinstance(cuerpo, list):
            raise ContratoInvalido(f"{ruta}: se esperaba lista")
        for i, it in enumerate(cuerpo):
            validar_contrato(it, esquema[0], f"{ruta}[{i}]")
    elif isinstance(cuerpo, bool) or not isinstance(cuerpo, esquema):
        raise ContratoInvalido(f"{ruta}: tipo {type(cuerpo).__name__}, se esperaba {esquema.__name__}")


def ahora_utc():
    return datetime.now(timezone.utc).replace(tzinfo=None)


class CircuitBreaker:
    """Tras `umbral` fallos seguidos deja de llamar al modulo durante `espera_s` segundos."""

    def __init__(self, umbral=3, espera_s=30):
        self.umbral, self.espera = umbral, timedelta(seconds=espera_s)
        self.fallos, self.abierto_desde, self.estado = 0, None, "CERRADO"
        self._l = threading.Lock()

    def permitir(self, ahora):
        with self._l:
            if self.estado == "CERRADO":
                return True
            if self.estado == "ABIERTO" and ahora - self.abierto_desde >= self.espera:
                self.estado = "SEMI_ABIERTO"
                return True            # una sola llamada de prueba
            return False

    def exito(self):
        with self._l:
            self.fallos, self.estado = 0, "CERRADO"

    def fallo(self, ahora):
        with self._l:
            self.fallos += 1
            if self.estado == "SEMI_ABIERTO" or self.fallos >= self.umbral:
                self.estado, self.abierto_desde = "ABIERTO", ahora


# Un breaker por modulo, compartido por todas las solicitudes del mismo proceso.
BREAKERS = {}


def breaker_de(nombre):
    return BREAKERS.setdefault(nombre, CircuitBreaker())


def transporte_http(metodo, url, cuerpo, headers, timeout):
    """Hace la llamada real. Devuelve (status, json). Timeouts y fallos de red se convierten en excepciones."""
    datos = json.dumps(cuerpo).encode() if cuerpo is not None else None
    req = urllib.request.Request(url, data=datos, method=metodo, headers={**headers, "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as e:
        try:
            return e.code, json.loads(e.read() or b"{}")
        except ValueError:
            return e.code, {}
    except (TimeoutError, ConnectionError, urllib.error.URLError, OSError) as e:
        raise ConnectionError(type(e).__name__) from e


class ClienteModulo:
    def __init__(self, modulo, secreto, reloj=ahora_utc, reintentos=1, breaker=None, transporte=transporte_http):
        """`modulo` es una fila de modulo_externo (id_modulo, nombre, base_url, timeout_ms)."""
        self.id_modulo, self.nombre, self.base_url = modulo["id_modulo"], modulo["nombre"], modulo["base_url"].rstrip("/")
        self.timeout = modulo["timeout_ms"] / 1000
        self.secreto, self.reloj, self.reintentos = secreto, reloj, reintentos
        self.breaker = breaker or breaker_de(self.nombre)
        self.transporte = transporte
        self.contratos = CONTRATOS.get(self.nombre, {})
        self.bitacora = []

    def _log(self, metodo, ruta, ms, resultado, status=None, detalle=None):
        self.bitacora.append({"id_modulo": self.id_modulo, "metodo": metodo, "ruta": ruta, "ms": ms,
                              "resultado": resultado, "http_status": status, "detalle": detalle, "fecha": self.reloj()})

    def llamar(self, metodo, ruta, params=None, cuerpo=None, usuario="anonimo", rol="PUBLICO", idem=None):
        ahora = self.reloj()
        if not self.breaker.permitir(ahora):
            self._log(metodo, ruta, 0, "CIRCUITO_ABIERTO")
            raise ModuloNoDisponible(f"{self.nombre}: circuito abierto")
        url = self.base_url + ruta + ("?" + urllib.parse.urlencode(params) if params else "")
        headers = {"X-Identidad": emitir_token_servicio(usuario, rol, self.secreto, ahora)}
        if idem:
            headers["Idempotency-Key"] = idem
        patron = "/" + ruta.strip("/").split("/")[0]            # /pedidos/7 -> /pedidos para buscar el contrato
        for _ in range(self.reintentos + 1):
            t0 = time.perf_counter()
            try:
                status, resp = self.transporte(metodo, url, cuerpo, headers, self.timeout)
            except ConnectionError as e:
                self._log(metodo, ruta, int((time.perf_counter() - t0) * 1000), "ERROR_TRANSITORIO", detalle={"error": str(e)})
                continue
            ms = int((time.perf_counter() - t0) * 1000)
            if status >= 500:
                self._log(metodo, ruta, ms, f"HTTP_{status}", status)
                continue
            if status >= 400:
                self._log(metodo, ruta, ms, f"HTTP_{status}", status)
                raise ErrorCliente(f"{self.nombre}: HTTP {status}", status, resp)
            esquema = self.contratos.get((metodo, patron))
            if esquema is not None:
                try:
                    validar_contrato(resp, esquema)
                except ContratoInvalido as e:
                    self._log(metodo, ruta, ms, "CONTRATO_INVALIDO", status, {"motivo": str(e)})
                    raise
            self.breaker.exito()
            self._log(metodo, ruta, ms, "OK", status)
            return resp
        self.breaker.fallo(ahora)
        raise ModuloNoDisponible(f"{self.nombre}: sin respuesta tras {self.reintentos + 1} intentos")


def agregar(llamadas):
    """Ejecuta las llamadas en paralelo; si un modulo falla, solo esa parte queda NO_DISPONIBLE."""
    with ThreadPoolExecutor(max_workers=max(1, len(llamadas))) as ex:
        futuros = {k: ex.submit(f) for k, f in llamadas.items()}
    resultado = {}
    for k, f in futuros.items():
        try:
            resultado[k] = {"estado": "OK", "datos": f.result()}
        except (ModuloNoDisponible, ErrorCliente, ContratoInvalido):
            resultado[k] = {"estado": "NO_DISPONIBLE", "mensaje": MENSAJE_DEGRADADO}
    return resultado


def preparar_items(items_navegador):
    """Del navegador solo se aceptan ids y cantidades. Cualquier precio que venga se descarta."""
    items = []
    for it in items_navegador:
        try:
            idp = int(it["id"])
        except (KeyError, TypeError, ValueError):
            raise ReglaNegocioError("Producto invalido en el carrito.")
        items.append({"id": idp, "cantidad": validar_cantidad(it.get("cantidad"))})
    if not items:
        raise ReglaNegocioError("El carrito esta vacio.")
    return items


def estado_stock(disponible):
    """Regla de presentacion definida en la Unidad II: 0 agotado, 1 a 3 quedan pocas, mas de 3 disponible."""
    if disponible is None:
        return "DESCONOCIDO"
    return "AGOTADO" if disponible <= 0 else "POCAS" if disponible <= 3 else "DISPONIBLE"
