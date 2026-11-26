"""
Correccion de iluminacion "tipo estudio": que el rostro se vea parejo, con
colores naturales y bien expuesto, como con luces de estudio.

Tres pasos, todos en CIELAB (L = luminosidad 0-100; a, b = color):
  1. Color: quita dominantes (luz amarilla de ampolleta, azul de sombra, verde de
     tubo fluorescente). El color (a, b) de la piel humana cae en una zona chica
     sin importar si es clara u oscura: tono h = atan2(b, a) en un rango angosto
     y una cantidad de color (croma) moderada. Una dominante corre la piel fuera
     de esa zona (la luz azul la deja casi gris, la amarilla demasiado
     amarilla); se corre el color de TODA la foto lo justo para volver a ella.
     La luminosidad de la piel no se toca.
  2. Relleno de sombras: como una luz de relleno. Se calcula la iluminacion
     general de la cara (la foto muy desenfocada) y se levantan las zonas que
     quedan por debajo del lado bien iluminado. Solo en la piel (por color) y
     dentro de un ovalo alrededor de la cara: el pelo, las cejas y la ropa
     oscura no son sombra y no se aclaran. El detalle fino (poros,
     cejas, pestanas) se conserva: solo cambia la luz de fondo.
  3. Exposicion: si la foto completa quedo oscura (ni lo mas claro de la escena
     llega casi a blanco) se aclara, sin llevar la piel mas alla de un tono
     natural. Una persona con ropa oscura en una foto bien expuesta no se aclara.

No cambia rasgos ni retoca la piel: equivale a ajustar balance de blancos,
sombras y exposicion, lo que aceptan los organismos que piden fotos sin editar
de mas. Aun asi, los formatos 'sin_edicion' (ej. Canada) no la usan.
"""

import math

import cv2
import numpy as np
from PIL import Image

# Zona de color de la piel en CIELAB. Tono (grados): medido en poblaciones de
# distintos origenes cae entre ~40 y ~62 (mas bajo = mas rojizo). Croma: la piel
# clara ronda 13-20 y la oscura 18-28; fuera de eso es una dominante.
TONO_PIEL_MIN, TONO_PIEL_MAX = 40.0, 62.0
CROMA_PIEL_MIN, CROMA_PIEL_MAX = 13.0, 28.0
CORRECCION_COLOR_MAXIMA = 12.0  # unidades de a/b: evita exagerar si la medicion falla
# Igualar la luz de la cara hacia su nivel medio: que parte de la diferencia se
# corrige en las zonas en sombra (se levantan) y en las muy iluminadas (se bajan).
# Menos de 1: una cara totalmente plana se ve artificial; algo de volumen es natural.
FUERZA_RELLENO = 0.9
FUERZA_BAJAR = 0.8
# Cuanto se puede alejar un pixel (en a/b) del color medido de la piel y seguir
# contando como piel para el relleno de sombras
SIGMA_COLOR_PIEL = 8.0
# La piel en sombra se reconoce hasta con 1/1.6 de la luminosidad de la iluminada
ESCALA_SOMBRA_MAXIMA = 1.6
# Exposicion. Calibrado con 12 fotos reales de carnet: lo mas claro de la escena
# da 86-97 en fotos bien expuestas y la piel (mediana de mejillas y nariz) 56-65
# en el original, 60-67 tras corregir color y sombras.
BLANCO_OBJETIVO = 92.0  # se aclara solo si lo mas claro de la ESCENA no llega a esto
GANANCIA_MAXIMA = 1.35  # tope para aclarar (fotos muy oscuras quedan con ruido)
PIEL_MAXIMA = 68.0  # la mediana de la piel no se lleva por encima de esto (se ve lavada)
# La luz general se calcula sobre una copia chica, con la cara de este ancho (px)
ANCHO_CARA_BASE = 64
# Desenfoque para separar la luz general del detalle: ancho de la cara / esto.
# Mas grande = sigue sombras mas chicas (cuencas de los ojos, costado de la nariz)
DIVISOR_SIGMA = 6


def _a_lab(imagen: Image.Image) -> np.ndarray:
    rgb = np.asarray(imagen.convert("RGB"), dtype=np.float32) / 255
    return cv2.cvtColor(rgb, cv2.COLOR_RGB2LAB)


def _piel(lab: np.ndarray, cara: tuple[float, float, float, float]) -> np.ndarray | None:
    """Pixeles (L, a, b) de mejillas y nariz: el centro-abajo de la caja de la
    cara, sin ojos ni pelo. Se descartan los mas oscuros (fosas nasales, barba)
    y los brillos. None si la cara es demasiado chica para medir."""
    x, y, w, h = cara
    alto, ancho = lab.shape[:2]
    x0, x1 = max(0, round(x + 0.2 * w)), min(ancho, round(x + 0.8 * w))
    y0, y1 = max(0, round(y + 0.45 * h)), min(alto, round(y + 0.85 * h))
    zona = lab[y0:y1, x0:x1].reshape(-1, 3)
    if len(zona) < 50:
        return None
    bajo, alto_l = np.percentile(zona[:, 0], [15, 95])
    return zona[(zona[:, 0] >= bajo) & (zona[:, 0] <= alto_l)]


def _correccion_color(piel: np.ndarray) -> tuple[float, float]:
    """(da, db) a sumar a toda la foto para llevar el color de la piel al punto
    mas cercano de su zona normal (0, 0 si ya esta adentro)."""
    a, b = float(np.median(piel[:, 1])), float(np.median(piel[:, 2]))
    tono = math.degrees(math.atan2(b, a))
    centro, medio_rango = (TONO_PIEL_MIN + TONO_PIEL_MAX) / 2, (TONO_PIEL_MAX - TONO_PIEL_MIN) / 2
    desvio = (tono - centro + 180) % 360 - 180
    tono_obj = math.radians(centro + max(-medio_rango, min(medio_rango, desvio)))
    croma_obj = max(CROMA_PIEL_MIN, min(CROMA_PIEL_MAX, math.hypot(a, b)))
    da, db = croma_obj * math.cos(tono_obj) - a, croma_obj * math.sin(tono_obj) - b
    largo = math.hypot(da, db)
    if largo == 0:
        return 0.0, 0.0
    k = min(1.0, CORRECCION_COLOR_MAXIMA / largo)
    return da * k, db * k


def _relleno_sombras(
    lab: np.ndarray,
    cara: tuple[float, float, float, float],
    color_piel: tuple[float, float, float],
    peso_persona: np.ndarray | None,
) -> np.ndarray:
    """Cuanto sumar a L en cada pixel (forma alto x ancho) para levantar las
    sombras de la piel de la cara hacia su lado bien iluminado."""
    x, y, w, h = cara
    alto, ancho = lab.shape[:2]
    k = min(1.0, ANCHO_CARA_BASE / w)
    tamano_chico = (max(1, round(ancho * k)), max(1, round(alto * k)))
    chico = cv2.resize(lab, tamano_chico, interpolation=cv2.INTER_AREA)
    peso = np.ones(chico.shape[:2], dtype=np.float32)
    if peso_persona is not None:
        peso = cv2.resize(peso_persona, tamano_chico, interpolation=cv2.INTER_AREA)

    # Solo la piel: lo oscuro por material (pelo, ropa negra, cejas) no es sombra
    # y no se debe aclarar. Se reconoce por el color: lejos del de la piel. La
    # piel en sombra tiene menos color (a, b se achican con L): se compara
    # escalando a la luminosidad de la piel iluminada, con tope para que lo muy
    # oscuro (pelo negro, ropa) no pase por piel.
    escala = np.clip(color_piel[2] / np.maximum(chico[..., 0], 1), 1, ESCALA_SOMBRA_MAXIMA)
    distancia = np.hypot(
        chico[..., 1] * escala - color_piel[0], chico[..., 2] * escala - color_piel[1]
    )
    piel = np.exp(-0.5 * (distancia / SIGMA_COLOR_PIEL) ** 2).astype(np.float32)
    piel = cv2.GaussianBlur(piel, (0, 0), max(0.5, w * k / 32))
    peso_base = peso * piel
    # Para levantar alcanza con que se parezca bastante a piel (asi el relleno
    # no queda a medias en la piel en sombra, que se parece algo menos)
    peso_levantar = peso * np.clip(piel / 0.5, 0, 1)

    # Luz general: desenfoque fuerte promediando solo la piel (si no, un fondo o
    # ropa claros u oscuros "contagian" los bordes de la cara)
    sigma = w * k / DIVISOR_SIGMA
    base = cv2.GaussianBlur(chico[..., 0] * peso_base, (0, 0), sigma) / (
        cv2.GaussianBlur(peso_base, (0, 0), sigma) + 1e-3
    )

    # Ovalo de la cara: de la frente al cuello
    filas, columnas = np.mgrid[0 : chico.shape[0], 0 : chico.shape[1]].astype(np.float32)
    cx, cy = (x + w / 2) * k, (y + h * 0.5) * k
    d = np.hypot((columnas - cx) / (0.65 * w * k), (filas - cy) / (0.7 * h * k))
    ovalo = np.clip((1.2 - d) / 0.4, 0, 1)  # 1 adentro, se desvanece hacia el borde

    centro = (d < 0.7) & (peso_base > 0.3)
    if not centro.any():
        return np.zeros((alto, ancho), dtype=np.float32)
    # Igualar hacia el nivel medio de la cara: el lado en sombra sube y el muy
    # iluminado baja un poco, asi la cara queda pareja sin quedar mas clara en
    # general (solo levantar las sombras hacia el lado claro la aclaraba toda)
    referencia = np.percentile(base[centro], 50)
    diferencia = referencia - base
    levantar = np.clip(diferencia, 0, None) * FUERZA_RELLENO * peso_levantar
    bajar = np.clip(-diferencia, 0, None) * FUERZA_BAJAR * peso_base
    cambio = (levantar - bajar) * ovalo
    return cv2.resize(cambio, (ancho, alto), interpolation=cv2.INTER_LINEAR)


def corregir_iluminacion(
    imagen: Image.Image,
    cara: tuple[float, float, float, float],
    mascara: Image.Image | None = None,
) -> Image.Image:
    """
    Devuelve una copia de 'imagen' con la iluminacion corregida (ver arriba).
    'cara' = (x, y, ancho, alto) de la caja del rostro en pixeles de 'imagen'.
    'mascara' (opcional) = contorno de la persona (255 = persona), del mismo
    tamano: mejora el relleno de sombras.
    """
    lab = _a_lab(imagen)
    piel = _piel(lab, cara)
    if piel is None:
        return imagen.copy()

    da, db = _correccion_color(piel)
    lab[..., 1] += da
    lab[..., 2] += db
    # (a, b, L) de la piel iluminada, ya corregida de color
    color_piel = (
        float(np.median(piel[:, 1])) + da,
        float(np.median(piel[:, 2])) + db,
        float(np.percentile(piel[:, 0], 75)),
    )

    peso = None
    if mascara is not None:
        peso = np.asarray(mascara.convert("L"), dtype=np.float32) / 255
    luz = lab[..., 0]
    luz += _relleno_sombras(lab, cara, color_piel, peso)

    # Exposicion: solo si la FOTO COMPLETA quedo oscura, o sea si ni lo mas claro
    # de la escena (fondo incluido, sin contar brillos sueltos) llega cerca del
    # blanco. Medirlo solo en la persona fallaba: con ropa y pelo oscuros "lo mas
    # claro" es la piel, y la aclaraba hasta dejarla lavada (piel 63 -> 82).
    paso = max(1, round(max(luz.shape) / 1000))  # basta una muestra
    claro = float(np.percentile(luz[::paso, ::paso], 99.5))
    ganancia = min(GANANCIA_MAXIMA, max(1.0, BLANCO_OBJETIVO / max(claro, 1)))
    # ...y aunque la escena este oscura, la piel no pasa de un tono natural
    piel_final = _piel(lab, cara)
    if piel_final is not None:
        piel_l = float(np.median(piel_final[:, 0]))
        ganancia = min(ganancia, max(1.0, PIEL_MAXIMA / max(piel_l, 1)))
    luz *= ganancia

    np.clip(luz, 0, 100, out=luz)
    rgb = cv2.cvtColor(lab, cv2.COLOR_LAB2RGB)
    return Image.fromarray((np.clip(rgb, 0, 1) * 255).round().astype(np.uint8))
