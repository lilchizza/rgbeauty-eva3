"""Genera las ilustraciones vectoriales propias del sitio (productos sin foto y servicios).

Los productos 1 a 3 usan fotografias reales (app/static/img/productos/<id>.png, ver docs/fotos_fuente).
Para cualquier producto basta guardar una foto <id>.jpg|png|webp en esa carpeta, o subirla desde el panel
(Productos > Subir foto); la foto tiene prioridad sobre la ilustracion.

    python scripts/generar_imagenes.py
"""
import os

BASE = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "app", "static", "img")
VINO, VINO_OSC, FRAM, BEIGE = "#8E1F48", "#661433", "#B5365F", "#F3EAE1"


def marco(contenido, w=480, h=360, fondo="#FFFFFF"):
    return f'''<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w} {h}" role="img" aria-hidden="true">
<rect width="{w}" height="{h}" fill="{fondo}"/>
<ellipse cx="{w/2}" cy="{h*0.88}" rx="{w*0.22}" ry="{h*0.035}" fill="#000" opacity=".08"/>
{contenido}</svg>'''


def oxidante():
    return (f'<rect x="170" y="110" width="140" height="190" rx="22" fill="{BEIGE}" stroke="{VINO}" stroke-width="3"/>'
            f'<rect x="160" y="84" width="160" height="40" rx="12" fill="{VINO}"/>'
            f'<rect x="188" y="160" width="104" height="92" rx="10" fill="#fff" stroke="{FRAM}" stroke-width="2"/>'
            f'<text x="240" y="196" text-anchor="middle" font-family="Georgia,serif" font-size="17" font-weight="700" fill="{VINO}">OXIDANTE</text>'
            f'<text x="240" y="218" text-anchor="middle" font-family="Georgia,serif" font-size="13" fill="{VINO_OSC}">20 vol · 900 ml</text>'
            f'<text x="240" y="240" text-anchor="middle" font-family="sans-serif" font-size="10" letter-spacing="2" fill="{FRAM}">PROFESIONAL</text>')


def spray():
    return (f'<rect x="196" y="120" width="88" height="180" rx="30" fill="#E9D5DB" stroke="{VINO}" stroke-width="3"/>'
            f'<rect x="214" y="70" width="52" height="56" rx="10" fill="{VINO}"/>'
            f'<rect x="226" y="52" width="44" height="22" rx="6" fill="{VINO_OSC}"/>'
            f'<rect x="206" y="170" width="68" height="84" rx="8" fill="#fff" stroke="{FRAM}" stroke-width="2"/>'
            f'<text x="240" y="204" text-anchor="middle" font-family="Georgia,serif" font-size="10.5" font-weight="700" fill="{VINO}">PROTECTOR</text>'
            f'<text x="240" y="222" text-anchor="middle" font-family="Georgia,serif" font-size="10.5" font-weight="700" fill="{VINO}">TÉRMICO</text>'
            f'<text x="240" y="242" text-anchor="middle" font-family="sans-serif" font-size="10" fill="{VINO_OSC}">200 ml</text>')


def cepillo():
    pines = "".join(f'<circle cx="{x}" cy="{y}" r="5" fill="{FRAM}"/>' for y in (118, 146, 174, 202) for x in (206, 226, 246, 266))
    return (f'<rect x="196" y="262" width="48" height="48" rx="0" fill="none"/>'
            f'<rect x="224" y="226" width="32" height="92" rx="14" fill="{VINO}" transform="rotate(0 240 272)"/>'
            f'<ellipse cx="240" cy="160" rx="64" ry="84" fill="{BEIGE}" stroke="{VINO}" stroke-width="3"/>'
            f'{pines}')


GENERICO = marco(f'<rect x="190" y="90" width="100" height="200" rx="26" fill="{BEIGE}" stroke="{VINO}" stroke-width="3"/>'
                 f'<rect x="212" y="62" width="56" height="36" rx="10" fill="{VINO}"/>'
                 f'<rect x="202" y="160" width="76" height="70" rx="8" fill="#fff" stroke="{FRAM}" stroke-width="2"/>'
                 f'<text x="240" y="202" text-anchor="middle" font-family="Georgia,serif" font-size="16" font-weight="700" fill="{VINO}">R&amp;G</text>')


def servicio(icono):
    fondo = (f'<defs><linearGradient id="g" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="{VINO_OSC}"/><stop offset="1" stop-color="{FRAM}"/></linearGradient></defs>'
             f'<rect width="480" height="360" fill="url(#g)"/>')
    return f'''<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 480 360" role="img" aria-hidden="true">{fondo}
<g fill="none" stroke="#fff" stroke-width="7" stroke-linecap="round" stroke-linejoin="round">{icono}</g>
<g fill="#fff" opacity=".9"><path d="M60 300l8-12 8 12-8 12z"/><path d="M92 300l8-12 8 12-8 12z"/><path d="M124 300l8-12 8 12-8 12z"/></g></svg>'''


SERVICIOS = {
    "corte": servicio('<circle cx="190" cy="230" r="34"/><circle cx="290" cy="230" r="34"/><path d="M212 204L330 90"/><path d="M268 204L150 90"/>'),
    "color": servicio('<path d="M170 250c0-60 30-110 70-150 40 40 70 90 70 150a70 70 0 0 1-140 0z"/><path d="M205 250a35 35 0 0 0 35 35"/>'),
    "tratamiento": servicio('<path d="M240 90c40 50 70 80 70 120a70 70 0 0 1-140 0c0-40 30-70 70-120z"/><path d="M335 120l10-24 10 24 24 10-24 10-10 24-10-24-24-10z"/>'),
}


def escribir(carpeta, nombre, svg):
    ruta = os.path.join(BASE, carpeta, nombre + ".svg")
    os.makedirs(os.path.dirname(ruta), exist_ok=True)
    with open(ruta, "w", encoding="utf-8") as f:
        f.write(svg)
    print("escrito", os.path.relpath(ruta))


if __name__ == "__main__":
    escribir("productos", "4", marco(oxidante()))
    escribir("productos", "5", marco(spray()))
    escribir("productos", "6", marco(cepillo()))
    escribir("productos", "generico", GENERICO)
    for n, svg in SERVICIOS.items():
        escribir("servicios", n, svg)
