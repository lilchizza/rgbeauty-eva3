"""Arranque de desarrollo: aplicacion en el puerto 5000 y, si RGB_SIM_EMBEBIDO=1, modulos simulados en el 5001."""
import threading

from werkzeug.serving import make_server

from app import create_app
from app.sim_modulos import crear_app_sim

if __name__ == "__main__":
    app = create_app()
    if app.config["SIM_EMBEBIDO"]:
        sim = crear_app_sim(app.config["SECRETO_MODULOS"])
        servidor = make_server("127.0.0.1", 5001, sim, threaded=True)
        threading.Thread(target=servidor.serve_forever, daemon=True).start()
        print("Modulos simulados (citas, ventas, inventario) escuchando en http://127.0.0.1:5001")
    print("Sitio en http://127.0.0.1:5000  |  Panel en http://127.0.0.1:5000/admin")
    app.run(host="127.0.0.1", port=5000, debug=False, threaded=True)
