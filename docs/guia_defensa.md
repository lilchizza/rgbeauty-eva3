# Guía de defensa – RG Beauty Spa (Unidad III)

Respuestas breves a las preguntas de la sección 5.2 de la evaluación. Todas se pueden demostrar en vivo.

1. **¿Qué necesidad resuelve?** Que la dueña (Romina Guzmán) y su asistente administren productos, contenido y precios sin depender de nadie, y que las clientas vean el catálogo con stock real, compren y consulten horarios de peluquería. Sin el sitio, todo se resuelve por WhatsApp e Instagram.
2. **¿Cómo se evita duplicar operaciones?** Cada compra envía una clave de idempotencia (`Idempotency-Key`) al módulo de ventas; si la clienta reenvía el formulario, se reutiliza el mismo pedido. Se prueba en PF-05 y PI-06.
3. **¿Qué se guarda y dónde?** Relacional (SQLite/PostgreSQL): usuarios, roles, páginas, bloques, auditoría, configuración de módulos. No relacional/archivos: fotos de producto en `data/fotos/` y bloques de contenido flexibles. Productos, precios, stock y pedidos son de otros módulos y solo se consultan por el gateway.
4. **¿Qué perfiles hacen operaciones sensibles?** Solo la dueña cambia precios, gestiona usuarios y módulos, y publica contenido; la asistente edita descripciones, sube fotos y deja páginas en revisión. Se verifica en el servidor con el decorador `requiere(permiso)` (PF-13, PS-05, PS-15).
5. **¿Qué prueba falló?** Ver la sección de discrepancias del informe; cada diferencia tiene causa, decisión y acción correctiva.
6. **¿Cómo se instala?** `pip install -r requirements.txt`, copiar `.env.example` a `.env`, `python scripts/inicializar_bd.py`, `python scripts/simuladores.py` y `python run.py` (detalle en README).
7. **¿Qué aportó cada integrante?** Completar con el historial real de Git (`git shortlog -sn`) y las tareas del tablero.

## Demostración sugerida (7 minutos)
Inicio → catálogo con filtros y ofertas → agregar al carrito → validaciones de datos → pedido confirmado → reservar hora → apagar el módulo de citas (degradación) → ingreso como asistente (precio bloqueado, subir foto) → ingreso como dueña (usuarios, auditoría) → ejecutar `python run_pruebas.py`.
