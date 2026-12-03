"""Ejecuta toda la bateria y deja el resultado en evidencias/pruebas.txt (con fecha, ambiente y tiempos reales).

  python run_pruebas.py            (variable opcional PR02_SEGUNDOS para alargar la prueba de carga; por defecto 15)
"""
import datetime
import io
import logging
import os
import platform
import sqlite3
import sys
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
logging.disable(logging.CRITICAL)


class R(unittest.TextTestResult):
    def __init__(s, *a, **k):
        super().__init__(*a, **k)
        s.filas, s.t0 = [], 0

    def startTest(s, t):
        s.t0 = time.perf_counter()
        super().startTest(t)

    def _f(s, t, e):
        n = t._testMethodName
        s.filas.append((n.split("_")[1], n.split("_", 2)[2], e, (time.perf_counter() - s.t0) * 1000))

    def addSuccess(s, t): super().addSuccess(t); s._f(t, "APROBADA")
    def addFailure(s, t, e): super().addFailure(t, e); s._f(t, "FALLIDA")
    def addError(s, t, e): super().addError(t, e); s._f(t, "ERROR")


buf, real = io.StringIO(), sys.stdout
sys.stdout = buf
raiz = os.path.dirname(os.path.abspath(__file__))
suite = unittest.defaultTestLoader.discover(os.path.join(raiz, "tests"), pattern="test_*.py", top_level_dir=raiz)
res = unittest.TextTestRunner(stream=io.StringIO(), resultclass=R, verbosity=0).run(suite)
sys.stdout = real
ahora = datetime.datetime.now().strftime("%d-%m-%Y %H:%M")
cab = [f"RG Beauty Spa - Ejecucion de pruebas Unidad III | fecha: {ahora}",
       f"Ambiente: Python {platform.python_version()} | SQLite {sqlite3.sqlite_version} | {platform.system()} {platform.machine()} | BD temporal con datos ficticios | modulos simulados por HTTP",
       "=" * 110, f"{'ID':7}{'Estado':11}{'ms':>10}  Descripcion"]
lin = [f"{i:7}{e:11}{ms:10.1f}  {d.replace('_', ' ')}" for i, d, e, ms in sorted(res.filas)]
pie = ["-" * 110, f"Total: {res.testsRun} | Aprobadas: {res.testsRun - len(res.failures) - len(res.errors)} | Falladas: {len(res.failures)} | Errores: {len(res.errors)}"]
for t, tb in res.failures + res.errors:
    pie += ["", "DETALLE " + t.id(), tb]
txt = "\n".join(cab + lin + pie + ["", "Mediciones:", buf.getvalue()])
print(txt)
os.makedirs(os.path.join(raiz, "evidencias"), exist_ok=True)
open(os.path.join(raiz, "evidencias", "pruebas.txt"), "w", encoding="utf-8").write(txt)
sys.exit(0 if res.wasSuccessful() else 1)
