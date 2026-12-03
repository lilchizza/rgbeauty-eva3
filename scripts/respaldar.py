"""Respaldo y restauracion. SQLite: API de respaldo del motor. PostgreSQL: usa pg_dump / psql (deben estar instalados).

  python scripts/respaldar.py respaldar            -> respaldos/rgbeauty-AAAAMMDD-HHMM.(db|sql)
  python scripts/respaldar.py restaurar ARCHIVO    -> restaura en la base indicada por RGB_DATABASE_URL (debe estar vacia)
"""
import os
import sqlite3
import subprocess
import sys
from datetime import datetime

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def respaldar_sqlite(origen, destino):
    os.makedirs(os.path.dirname(os.path.abspath(destino)), exist_ok=True)
    a, b = sqlite3.connect(origen), sqlite3.connect(destino)
    a.backup(b)
    a.close(); b.close()


def restaurar_sqlite(archivo, destino):
    if os.path.exists(destino) and os.path.getsize(destino) > 0:
        raise SystemExit("La base de destino no esta vacia; no se sobrescribe.")
    respaldar_sqlite(archivo, destino)


if __name__ == "__main__":
    import warnings
    warnings.simplefilter("ignore")
    from app.config import RAIZ, cargar_config
    url = cargar_config()["DATABASE_URL"]
    marca = datetime.now().strftime("%Y%m%d-%H%M")
    if len(sys.argv) < 2 or sys.argv[1] not in ("respaldar", "restaurar"):
        raise SystemExit(__doc__)
    if url.startswith("sqlite"):
        ruta = url.replace("sqlite:///", "", 1)
        if sys.argv[1] == "respaldar":
            d = os.path.join(RAIZ, "respaldos", f"rgbeauty-{marca}.db"); respaldar_sqlite(ruta, d); print("Respaldo:", d)
        else:
            restaurar_sqlite(sys.argv[2], ruta); print("Restaurado en", ruta)
    else:
        if sys.argv[1] == "respaldar":
            d = os.path.join(RAIZ, "respaldos", f"rgbeauty-{marca}.sql"); os.makedirs(os.path.dirname(d), exist_ok=True)
            subprocess.run(["pg_dump", "--no-owner", "-f", d, url], check=True); print("Respaldo:", d)
        else:
            subprocess.run(["psql", url, "-f", sys.argv[2]], check=True); print("Restaurado")
