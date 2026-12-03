def _lin(c):
    c = c / 255
    return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4
def luminancia(hexcol):
    h = hexcol.lstrip("#"); r, g, b = (int(h[i:i+2], 16) for i in (0, 2, 4))
    return 0.2126*_lin(r) + 0.7152*_lin(g) + 0.0722*_lin(b)
def ratio(fg, bg):
    a, b = sorted((luminancia(fg), luminancia(bg)), reverse=True)
    return (a + 0.05) / (b + 0.05)
# (descripcion, texto, fondo, minimo exigido WCAG 2.1 AA)
PARES = [
 ("Texto principal sobre blanco",            "#3A3A3A", "#FFFFFF", 4.5),
 ("Texto principal sobre beige de fondo",    "#3A3A3A", "#F3EAE1", 4.5),
 ("Texto de boton primario (blanco/vino)",   "#FFFFFF", "#8E1F48", 4.5),
 ("Texto de boton de categoria (blanco/frambuesa)", "#FFFFFF", "#B5365F", 4.5),
 ("Enlaces y titulos vino sobre blanco",     "#8E1F48", "#FFFFFF", 4.5),
 ("Vino sobre beige",                        "#8E1F48", "#F3EAE1", 4.5),
 ("Pie de pagina (texto claro sobre vino oscuro)", "#F3E7E8", "#661433", 4.5),
 ("Etiqueta Oferta (magenta/blanco)",        "#A3126F", "#FFFFFF", 4.5),
 ("Icono de WhatsApp (blanco/verde oscuro)", "#FFFFFF", "#1B7F3B", 3.0),
 ("Frambuesa B5365F como borde de campo (UI)", "#B5365F", "#FFFFFF", 3.0),
 ("Mensaje de exito (verde oscuro/verde claro)", "#24511A", "#E4EFD6", 4.5),
 ("Mensaje de error (rojo/rosa palido)",     "#9F1D14", "#FDECEA", 4.5),
 ("Mensaje de aviso (ocre/crema)",           "#6B4200", "#FFF1D6", 4.5),
 ("Texto secundario gris sobre blanco",      "#595959", "#FFFFFF", 4.5),
 ("Horario ocupado (gris/gris claro)",       "#6B6B6B", "#EDEDED", 4.5),
]
# Usos PROHIBIDOS por la guia de estilo (decision tras la corrida 1 de PA-01): deben seguir sin cumplir AA,
# lo que justifica la prohibicion.
PROHIBIDOS = [("Rosa claro E9A8BA como texto sobre blanco", "#E9A8BA", "#FFFFFF", 4.5)]
