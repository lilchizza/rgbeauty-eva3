# RG Beauty Spa · Sitio web, API Gateway y administración de usuarios (Unidad III)

Módulo implementado: sitio público (catálogo con stock, carrito y pago, reserva de hora) y panel de administración
(contenido con flujo de publicación, productos, usuarios y roles, auditoría, estado de módulos). Los módulos de
citas, ventas e inventario son de otros equipos: aquí se **simulan por HTTP** (`app/sim_modulos.py`).

## Requisitos
- Python 3.10 o superior (probado con 3.12 en Linux). Sin internet para el modo local.
- `pip install -r requirements.txt` (Flask; psycopg solo si usas PostgreSQL).
- Para correr las pruebas: `pip install -r requirements-dev.txt`.

## Puesta en marcha (local, SQLite)
```bash
python -m venv .venv && source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -r requirements-dev.txt
cp .env.example .env                                     # Windows: copy .env.example .env  (y completa los secretos)
python scripts/inicializar_bd.py --demo                  # crea tablas y datos ficticios; muestra las claves demo UNA vez
python run.py                                            # sitio :5000, modulos simulados :5001
```
Abre http://127.0.0.1:5000 (sitio) y http://127.0.0.1:5000/admin (panel). Usuarios demo: `duena@rgbeauty.test`
y `asistente@rgbeauty.test`; la clave es la que mostró el script (se genera al azar; puedes fijarla con
`RGB_CLAVE_DUENA` y `RGB_CLAVE_ASISTENTE` antes de ejecutarlo).

## Ejecutar en Visual Studio Code (Windows)
1. Instala Python 3.10+ (marca *Add python.exe to PATH*) y la extensión **Python** de VS Code.
2. `Archivo > Abrir carpeta...` y elige la carpeta `rgbeauty-unidad3` (la que contiene `run.py`).
3. `Terminal > Nueva terminal` (PowerShell) y ejecuta, en este orden:
```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1          # si PowerShell bloquea el script: Set-ExecutionPolicy -Scope Process RemoteSigned
pip install -r requirements-dev.txt
copy .env.example .env
python scripts/inicializar_bd.py --demo   # anota las dos contrasenas que muestra
python run.py
```
4. Abre http://127.0.0.1:5000 en el navegador. Para detener el servidor: `Ctrl + C` en la terminal.
5. Si VS Code pregunta por el intérprete: `Ctrl+Shift+P > Python: Select Interpreter` y elige el de `.venv`.
También puedes usar **Ejecutar y depurar (F5)**: la configuración «RG Beauty: sitio» ya está en `.vscode/launch.json`.

## Fotos reales de los productos
Los productos 1 a 3 usan fotografías reales del catálogo de RG Beauty (`app/static/img/productos/<id>.png`, recortadas de capturas de
rgbeautyshop.cl; origen en `docs/fotos_fuente/`) y los productos 4 a 6 una ilustración propia (`<id>.svg`). Para poner la foto
original de un producto hay dos caminos: (1) desde el panel, **Productos > Subir foto** (JPG, PNG o WEBP de hasta 2 MB; se guarda
en `data/fotos/` y reemplaza a la imagen del proyecto) o (2) copiar el archivo como `app/static/img/productos/<id>.jpg|png|webp`.
**Quitar foto subida** devuelve la imagen original. Las ilustraciones se regeneran con `python scripts/generar_imagenes.py`.

Datos del negocio (WhatsApp, Instagram, horario) están en `app/config.py` y pueden cambiarse con `RGB_WHATSAPP` y `RGB_HORARIO` en `.env`.
Para revisar el sitio en un navegador real: `python scripts/verificar_sitio.py` (requiere `pip install playwright` y `playwright install chromium`).

## Base de datos en la nube (PostgreSQL administrado)
1. Crea una base en Neon o Supabase (plan gratuito) y copia la cadena de conexión.
2. En `.env`: `RGB_DATABASE_URL=postgresql://usuario:clave@host:5432/base?sslmode=require` (nunca la subas a Git).
3. `pip install "psycopg[binary]"` y luego `python scripts/probar_postgres.py` (crea el esquema, inserta, lee, verifica una restricción y limpia).
4. `python scripts/inicializar_bd.py --demo` y `python run.py`: la aplicación usa la base en la nube sin cambiar código.
El mismo esquema (`db/schema.sql`) genera `db/schema_postgresql.sql` y `db/schema_sqlite.sql` (`--exportar-sql`).

## Pruebas
```bash
python run_pruebas.py          # 64 pruebas; deja el resultado en evidencias/pruebas.txt (PR02_SEGUNDOS=600 para 10 min de carga)
python scripts/capturas.py     # regenera evidencias/capturas/*.png
```

## Producción (guía)
`RGB_ENTORNO=produccion` exige `RGB_SECRET_KEY` y `RGB_SECRETO_MODULOS`, activa cookies `Secure` y HSTS.
Ejecutar con `gunicorn wsgi:app` detrás de HTTPS. Las URL de los módulos reales se cambian en la tabla `modulo_externo`.
El circuit breaker es por proceso: con varios workers cada uno mantiene su estado.

## Respaldo
`python scripts/respaldar.py respaldar` y `python scripts/respaldar.py restaurar ARCHIVO` (SQLite con la API del motor;
PostgreSQL con `pg_dump`/`psql`, que deben estar instalados).

## Estructura
`app/` código (reglas, seguridad, gateway, servicios, rutas, plantillas) · `db/` esquema · `scripts/` utilidades ·
`tests/` pruebas · `evidencias/` resultados y capturas · `docs/` guía de defensa.
