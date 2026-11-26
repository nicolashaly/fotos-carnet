"""Dibuja el recuadro negro con texto blanco en la parte inferior de la foto."""

from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

# --- Ajustes visuales del letrero --------------------------------------------
# Alto por defecto del recuadro: crece segun cuantas lineas de texto tenga
# (2 lineas -> 16% de la foto, 3 lineas -> 24%, etc.). En la app se puede
# subir o bajar a mano entre FRACCION_MINIMA y FRACCION_MAXIMA.
PROPORCION_ALTURA_POR_LINEA = 0.08
FRACCION_MINIMA, FRACCION_MAXIMA = 0.08, 0.50
MARGEN_HORIZONTAL = 0.05  # margen a cada lado para que el texto no toque los bordes
MARGEN_VERTICAL = 0.10  # idem arriba y abajo, como fraccion del alto del recuadro
INTERLINEADO = 1.15  # alto de cada linea respecto del tamano de la letra
TAMANO_FUENTE_MINIMO = 6
# -----------------------------------------------------------------------------

# Fuentes de Windows, en orden de preferencia (la primera que exista se usa)
_FUENTES_CANDIDATAS = [
    Path(r"C:\Windows\Fonts\arialbd.ttf"),  # Arial negrita
    Path(r"C:\Windows\Fonts\arial.ttf"),
]


def fraccion_banda(n_lineas: int) -> float:
    """Parte del alto de la foto que tapa por defecto el letrero con 'n_lineas'."""
    return PROPORCION_ALTURA_POR_LINEA * n_lineas


def _cargar_fuente(tamano: int) -> ImageFont.FreeTypeFont:
    for ruta in _FUENTES_CANDIDATAS:
        if ruta.is_file():
            return ImageFont.truetype(str(ruta), tamano)
    # Respaldo si no se encuentra ninguna fuente de Windows (ej. en otro sistema operativo)
    return ImageFont.load_default(size=tamano)


def _cabe(lineas: list[str], tamano: int, ancho_max: float, alto_max: float) -> bool:
    fuente = _cargar_fuente(tamano)
    alto_texto = tamano * (1 + INTERLINEADO * (len(lineas) - 1))
    return alto_texto <= alto_max and all(fuente.getlength(l) <= ancho_max for l in lineas)


def agregar_letrero(
    imagen: Image.Image, lineas: list[str], fraccion: float | None = None
) -> Image.Image:
    """
    Dibuja un recuadro negro en la parte inferior de 'imagen' (de alto 'fraccion'
    de la foto; por defecto segun la cantidad de lineas) con 'lineas' de texto
    blanco centradas, en la letra mas grande que quepa en el recuadro tanto a lo
    alto como a lo ancho. Devuelve una copia nueva; no modifica la original.
    """
    lineas = [l for l in lineas if l]
    if not lineas:
        return imagen
    if fraccion is None:
        fraccion = fraccion_banda(len(lineas))

    resultado = imagen.copy()
    ancho, alto = resultado.size
    dibujo = ImageDraw.Draw(resultado)

    alto_banda = round(alto * fraccion)
    arriba_banda = alto - alto_banda
    dibujo.rectangle([0, arriba_banda, ancho, alto], fill="black")

    ancho_max = ancho * (1 - 2 * MARGEN_HORIZONTAL)
    alto_max = alto_banda * (1 - 2 * MARGEN_VERTICAL)

    # Busqueda binaria del tamano de letra mas grande que cabe
    menor, mayor = TAMANO_FUENTE_MINIMO, max(TAMANO_FUENTE_MINIMO, round(alto_max))
    while menor < mayor:
        medio = (menor + mayor + 1) // 2
        if _cabe(lineas, medio, ancho_max, alto_max):
            menor = medio
        else:
            mayor = medio - 1
    tamano = menor
    fuente = _cargar_fuente(tamano)

    # Cada linea se centra en su "renglon" con anchor "mm" (centro exacto del
    # texto), asi el bloque queda centrado de verdad en el recuadro
    paso = tamano * INTERLINEADO
    alto_bloque = tamano + paso * (len(lineas) - 1)
    y = arriba_banda + (alto_banda - alto_bloque) / 2 + tamano / 2
    for linea in lineas:
        dibujo.text((ancho / 2, y), linea, font=fuente, fill="white", anchor="mm")
        y += paso

    return resultado
