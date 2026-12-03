"""Punto de entrada para produccion, por ejemplo: gunicorn wsgi:app (con RGB_ENTORNO=produccion)."""
from app import create_app

app = create_app()
