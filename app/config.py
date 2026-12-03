"""Configuracion leida desde variables de entorno (y desde .env si existe).

Los secretos nunca estan en el codigo: en produccion la aplicacion se niega a iniciar si faltan.
"""
import os
import re
import secrets
import warnings
from datetime import timedelta

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _leer_env_archivo(ruta):
    if not os.path.exists(ruta):
        return
    with open(ruta, encoding="utf-8") as f:
        for linea in f:
            linea = re.split(r"\s#", linea, maxsplit=1)[0].strip()      # solo '#' precedido de espacio es comentario
            if linea and not linea.startswith("#") and "=" in linea:
                k, v = linea.split("=", 1)
                os.environ.setdefault(k.strip(), v.strip())


def cargar_config(sobrescribir=None):
    _leer_env_archivo(os.path.join(RAIZ, ".env"))
    entorno = os.environ.get("RGB_ENTORNO", "desarrollo")
    cfg = {
        "ENTORNO": entorno,
        "DATABASE_URL": os.environ.get("RGB_DATABASE_URL", "sqlite:///" + os.path.join(RAIZ, "data", "rgbeauty.db")),
        "SECRET_KEY": os.environ.get("RGB_SECRET_KEY", ""),
        "SECRETO_MODULOS": os.environ.get("RGB_SECRETO_MODULOS", ""),
        "SIM_EMBEBIDO": os.environ.get("RGB_SIM_EMBEBIDO", "1") == "1",
        "SESSION_COOKIE_HTTPONLY": True,
        "SESSION_COOKIE_SAMESITE": "Lax",
        "SESSION_COOKIE_SECURE": entorno == "produccion",
        "PERMANENT_SESSION_LIFETIME": timedelta(minutes=30),
        "WHATSAPP": os.environ.get("RGB_WHATSAPP", "+56 9 7630 4273"),
        "INSTAGRAM": "https://www.instagram.com/rgbeautystudio_/",
        "INSTAGRAM_USUARIO": "@rgbeautystudio_",
        "HORARIO": os.environ.get("RGB_HORARIO", "Martes a sábado"),
        "DUENA_NOMBRE": "Romina Guzmán",
        "FOTOS_DIR": os.path.join(RAIZ, "data", "fotos"),
        "CORREOS_LOG": os.path.join(RAIZ, "data", "correos_simulados.log"),
        "MAX_CONTENT_LENGTH": 64 * 1024,
        "RELOJ": None,  # las pruebas pueden inyectar un reloj propio
    }
    if sobrescribir:
        cfg.update(sobrescribir)
    for clave in ("SECRET_KEY", "SECRETO_MODULOS"):
        if not cfg[clave]:
            if cfg["ENTORNO"] == "produccion":
                raise RuntimeError(f"Falta la variable de entorno para {clave}; en produccion es obligatoria.")
            cfg[clave] = secrets.token_hex(32)
            warnings.warn(f"{clave} no configurada: se genero una temporal para esta ejecucion (solo desarrollo).")
    return cfg
