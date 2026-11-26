"""
Remocion de fondo con modelos preentrenados de segmentacion (rembg).

Se usan dos modelos:
  - MODELO_MASCARA (u2net_human_seg): rapido (<1 s). Sirve para ubicar el pelo al
    encuadrar y para la vista previa sin fondo.
  - MODELO_FONDO (bria-rmbg = RMBG-2.0 de BRIA): lento en CPU (~13 s) pero con el
    mejor borde en pelo. Se usa solo al exportar. Comparado con birefnet-portrait
    (borde mas difuso) y birefnet-massive (borde duro, pierde pelos finos).

    LICENCIA: RMBG-2.0 es solo para uso NO comercial (CC BY-NC 4.0). Para cobrar
    por las fotos hay que conseguir licencia de BRIA o volver a
    MODELO_FONDO = "birefnet-portrait" (licencia libre, calidad algo menor).

La primera vez que se usa cada modelo, rembg lo descarga automaticamente desde
internet (~170 MB y ~1 GB); despues queda guardado localmente y todo funciona
sin conexion.

Los imports de 'rembg' y 'pymatting' se hacen adentro de las funciones (no al
principio del archivo) para que la aplicacion arranque rapido: cargan
onnxruntime/numba, que son pesados.
"""

import threading

import cv2
import numpy as np
from PIL import Image, ImageColor

MODELO_MASCARA = "u2net_human_seg"
MODELO_FONDO = "bria-rmbg"  # ver LICENCIA arriba

# Colores de fondo mas usados en fotos de documento (el primero es el inicial).
# Los formatos dicen cuales aceptan por nombre (clave 'fondos' en formatos.json).
COLORES_FONDO = [
    ("Blanco", "#FFFFFF"),
    ("Blanco hueso", "#F3EFE6"),  # "cream" / "off-white"
    ("Gris claro", "#D9D9D9"),
    ("Celeste", "#CFE2F3"),
    ("Azul", "#3A6EB5"),  # carnet de identidad de varios paises de Asia
    ("Rojo", "#C8102E"),
]
# Un color elegido a mano cuenta como el de la lista mas parecido si esta a menos
# de esta distancia (Delta E en CIELAB; ~2 apenas se nota, ~10 ya es otro tono)
DISTANCIA_MAXIMA_COLOR = 10.0
# Mechones sueltos: lo mas delgado que este radio (fraccion del ancho de la cara)
# se considera mechon. Probado en 5 fotos: 0.04-0.06 los quita limpios sin tocar
# el contorno; 0.09 ya redondea el pelo y le quita textura.
RADIO_MECHONES = 0.05
# Y de eso, solo se quita lo que parece un mechon suelto: sobresale del contorno
# al menos SOBRESALE_MINIMO (fraccion del ancho de la cara), es alargado (area /
# largo^2 <= PROPORCION_MAXIMA) y no es una motita (lado >= AREA_MINIMA * ancho
# de cara). Medido en 5 fotos: los rulos sueltos de un hombre sobresalen 0.08-0.13
# con proporcion 0.3-0.4; un lobulo de pelo ondulado sobresale 0.06 pero con
# proporcion 2.9 (ancho), y el pelo liso nunca pasa de 0.03.
# Pincel inteligente (ver ajustar_zona_pintada): la parte del trazo mas adentro
# que NUCLEO_TRAZO (fraccion del medio ancho del trazo) es segura (fondo o persona);
# el resto del trazo y una franja de MARGEN_TRAZO alrededor la decide el color.
# Probado con una pantalla negra junto a pelo oscuro: 0.5 dejaba mas restos de
# la pantalla en el borde; todo el trazo como fondo se comia el pelo que rozaba.
NUCLEO_TRAZO = 0.4
MARGEN_TRAZO = 0.6
SOBRESALE_MINIMO_MECHON = 0.05
PROPORCION_MAXIMA_MECHON = 1.0
AREA_MINIMA_MECHON = 0.02
# Pelitos finos sueltos (hebras sueltas y frizz, casi siempre semitransparentes):
# se recorta lo que se aleja del contorno suavizado del pelo (lo mas delgado que
# RADIO_PELITOS desaparece del contorno) mas de MARGEN_PELITOS, desvaneciendolo
# en DIFUMINADO_PELITOS (todo en fraccion del ancho de la cara). Calibrado con
# 20 fotos reales: con difuminado 0.006 las puntas quedaban cortadas de golpe y
# con 0.018 el borde se veia borroso.
RADIO_PELITOS = 0.012
MARGEN_PELITOS = 0.003
DIFUMINADO_PELITOS = 0.012
# En pelo rizado o crespo los "pelitos" son la textura del pelo: recortarlos se
# nota como edicion. Si lo que se quitaria tiene en promedio mas de este grosor
# a lo largo del contorno (fraccion del ancho de la cara), no se toca. Medido:
# pelo rizado 0.0054; liso, ondulado y corto, 0.0021 como maximo.
GROSOR_MAXIMO_PELITOS = 0.0035

_sesiones = {}
# Las sesiones se pueden precargar desde otro hilo: un candado por modelo, asi
# usar el modelo rapido no espera a que termine de cargar el lento
_candados = {MODELO_MASCARA: threading.Lock(), MODELO_FONDO: threading.Lock()}


def precargar_modelos() -> None:
    """Carga los modelos en memoria (llamar en segundo plano al abrir la app, asi
    la primera foto no tiene que esperar la carga)."""
    for nombre in (MODELO_MASCARA, MODELO_FONDO):
        _obtener_sesion(nombre)


def _obtener_sesion(nombre: str):
    with _candados[nombre]:
        if nombre not in _sesiones:
            from rembg import new_session

            _sesiones[nombre] = new_session(nombre)
        return _sesiones[nombre]


def mascara_persona(imagen: Image.Image, precisa: bool = False) -> Image.Image:
    """
    Mascara en escala de grises del tamano de 'imagen' (255 = persona, 0 = fondo),
    calculada sobre una copia reducida. Sirve para ubicar el pelo y para la vista
    previa sin fondo.
    precisa=False: MODELO_MASCARA, <1 s, pero deja restos de fondo en el pelo.
    precisa=True: MODELO_FONDO, ~12 s, el mismo borde limpio que al exportar
    (la app la calcula en segundo plano y la cambia apenas esta lista).
    """
    from rembg import remove

    reducida = imagen.copy()
    reducida.thumbnail((1024, 1024))
    modelo = MODELO_FONDO if precisa else MODELO_MASCARA
    mascara = remove(reducida, session=_obtener_sesion(modelo), only_mask=True)
    return mascara.resize(imagen.size, Image.Resampling.BILINEAR)


def _lab(color: str) -> np.ndarray:
    rgb = np.array([[ImageColor.getrgb(color)[:3]]], dtype=np.float32) / 255
    return cv2.cvtColor(rgb, cv2.COLOR_RGB2LAB)[0, 0]


def color_aceptado(color: str, aceptados: list[str] | None) -> bool:
    """
    ¿El fondo 'color' ("#RRGGBB") cumple con un formato que acepta los colores
    'aceptados' (nombres de COLORES_FONDO)? None = el formato no exige color.
    Un color de la lista cuenta solo si esta entre los aceptados; uno elegido a
    mano, si se parece lo suficiente a uno aceptado (DISTANCIA_MAXIMA_COLOR).
    """
    if aceptados is None:
        return True
    aceptados = {nombre.lower() for nombre in aceptados}
    color = color.upper()
    for nombre, valor in COLORES_FONDO:
        if valor == color:
            return nombre.lower() in aceptados
    lab = _lab(color)
    distancia, nombre = min(
        (float(np.linalg.norm(lab - _lab(valor))), nombre) for nombre, valor in COLORES_FONDO
    )
    return nombre.lower() in aceptados and distancia <= DISTANCIA_MAXIMA_COLOR


def suavizar_mechones(alfa: np.ndarray, ojos_y: float, ancho_cara: float) -> np.ndarray:
    """
    Quita los mechones sueltos que sobresalen del contorno del pelo (rulos
    parados, pelos electrizados): contra un fondo liso se ven como garabatos.
    No toca la textura normal del borde (ej. pelo ondulado): ver
    SOBRESALE_MINIMO_MECHON y siguientes.
    'alfa' = mascara de la persona (0 a 1, alto x ancho). Devuelve una nueva.

    Se "pasa una goma" circular (apertura morfologica) por la silueta: lo mas
    delgado que la goma desaparece y la masa del pelo queda igual. Solo se toca
    lo que esta sobre la linea de los ojos (asi no se afectan orejas, aros,
    hombros ni el pelo largo que cae a los lados), se incluye el halo de hebras
    semitransparentes que rodea cada mechon (si no, queda un rastro gris) y la
    union con el resto del pelo se difumina para que el contorno quede natural.
    """
    radio = max(2, round(RADIO_MECHONES * ancho_cara))
    fila = max(0, min(alfa.shape[0], int(ojos_y)))
    # Se extiende la silueta mas alla de los bordes: el pelo que sigue fuera del
    # recorte no debe confundirse con un mechon delgado
    solida = cv2.copyMakeBorder(
        (alfa > 0.5).astype(np.uint8), radio, radio, radio, radio, cv2.BORDER_REPLICATE
    )
    disco = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * radio + 1, 2 * radio + 1))
    abierta = cv2.morphologyEx(solida, cv2.MORPH_OPEN, disco)[radio:-radio, radio:-radio]
    solida = solida[radio:-radio, radio:-radio]

    delgado = ((solida == 1) & (abierta == 0)).astype(np.uint8)
    delgado[fila:, :] = 0

    # De lo delgado, solo son "mechones sueltos" las partes que sobresalen bastante
    # del contorno y son alargadas. Lo demas es la textura normal del borde del
    # pelo (puntitas de un pelo ondulado, pelitos finos): quitarlo se nota como
    # edicion, asi que se deja tal cual.
    sobresale = cv2.distanceTransform((1 - abierta).astype(np.uint8), cv2.DIST_L2, 5)
    n, etiquetas, datos, _ = cv2.connectedComponentsWithStats(delgado, connectivity=8)
    mechones = np.zeros_like(delgado)
    for i in range(1, n):
        area = int(datos[i, cv2.CC_STAT_AREA])
        if area < (AREA_MINIMA_MECHON * ancho_cara) ** 2:
            continue  # motita o pelito suelto finisimo
        parte = etiquetas == i
        largo = float(sobresale[parte].max())
        if largo >= SOBRESALE_MINIMO_MECHON * ancho_cara and area / largo**2 <= PROPORCION_MAXIMA_MECHON:
            mechones[parte] = 1
    if mechones.any():
        semi = max(1, radio // 2)
        halo = cv2.dilate(mechones, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * semi + 1,) * 2))
        halo[abierta == 1] = 0  # sin entrar en la masa del pelo
        halo[fila:, :] = 0
        quitar = cv2.GaussianBlur(halo.astype(np.float32), (0, 0), max(1.0, radio / 6))
        alfa = alfa * (1 - np.clip(quitar * 1.3, 0, 1))
    return quitar_pelitos(alfa, ojos_y, ancho_cara)


def quitar_pelitos(alfa: np.ndarray, ojos_y: float, ancho_cara: float) -> np.ndarray:
    """
    Quita los pelitos finos sueltos (hebras que se escapan del contorno, frizz):
    se desvanece lo que se aleja del contorno suavizado del pelo mas de
    MARGEN_PELITOS. Solo sobre la linea de los ojos (con una transicion suave) y
    no en pelo rizado (ver GROSOR_MAXIMO_PELITOS). Devuelve una mascara nueva.
    """
    radio = max(2, round(RADIO_PELITOS * ancho_cara))
    fila = max(0, min(alfa.shape[0], int(ojos_y)))
    solida = cv2.copyMakeBorder(
        (alfa > 0.5).astype(np.uint8), radio, radio, radio, radio, cv2.BORDER_REPLICATE
    )
    disco = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * radio + 1, 2 * radio + 1))
    contorno = cv2.morphologyEx(solida, cv2.MORPH_OPEN, disco)[radio:-radio, radio:-radio]
    fuera = cv2.distanceTransform((1 - contorno).astype(np.uint8), cv2.DIST_L2, 5)
    margen = MARGEN_PELITOS * ancho_cara
    difuminado = max(1.0, DIFUMINADO_PELITOS * ancho_cara)
    quitar = np.clip((fuera - margen) / difuminado, 0, 1)
    # Solo sobre los ojos, apagandose hacia la linea de los ojos (orejas, aros y
    # pelo largo a los lados quedan como estan)
    transicion = max(1, round(0.1 * ancho_cara))
    zona = np.zeros(alfa.shape[0])
    zona[:fila] = np.clip((fila - np.arange(fila)) / transicion, 0, 1)
    quitado = alfa * quitar * zona[:, None]
    if not quitado.any():
        return alfa

    # Pelo rizado: lo que se quitaria es la textura del pelo, no pelitos sueltos
    contornos, _ = cv2.findContours(
        (alfa[:fila] > 0.5).astype(np.uint8), cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE
    )
    largo = max((cv2.arcLength(c, False) for c in contornos), default=0.0)
    if largo == 0 or quitado.sum() / largo > GROSOR_MAXIMO_PELITOS * ancho_cara:
        return alfa
    return alfa - quitado


def ajustar_zona_pintada(
    alfa: np.ndarray, rgb: np.ndarray, zonas: np.ndarray, quitar: bool = True
) -> np.ndarray:
    """
    Pincel inteligente sobre la mascara de la persona. 'zonas' (0 a 1, alto x
    ancho) marca lo que el usuario pinto; 'alfa' = mascara actual (0 a 1), 'rgb'
    = la foto (0 a 1). Devuelve la mascara corregida.
      quitar=True: lo pintado es fondo que el modelo dejo como persona (ej. una
        pantalla negra junto a un pelo oscuro).
      quitar=False (recuperar): lo pintado es persona que el modelo quito (ej. un
        mechon o un rulo).

    No se pinta a lo bruto: al quitar, el centro del trazo se toma como fondo
    seguro (la pantalla y el pelo oscuros se parecen demasiado para dejarlo solo
    al color); en el resto del trazo, y en todo el trazo al recuperar, decide
    el color (matting por color, closed-form de pymatting): lo que se parece al
    pelo o la piel se queda / vuelve y lo que se parece al fondo se va. Asi un
    trazo rapido no se come el pelo que roza ni recupera el fondo que rodea al
    mechon, y el borde queda natural. Solo cambia cerca del trazo, y solo en el
    sentido pedido (quitar nunca agrega; recuperar nunca quita).
    """
    from pymatting import estimate_alpha_cf

    pintado = (zonas > 0.5).astype(np.uint8)
    if not pintado.any():
        return alfa
    grosor = float(cv2.distanceTransform(pintado, cv2.DIST_L2, 5).max())  # medio ancho
    margen = max(4, round(grosor * MARGEN_TRAZO))
    filas, columnas = np.nonzero(pintado)
    y0, y1 = max(0, filas.min() - 3 * margen), min(alfa.shape[0], filas.max() + 3 * margen + 1)
    x0, x1 = max(0, columnas.min() - 3 * margen), min(alfa.shape[1], columnas.max() + 3 * margen + 1)
    a = alfa[y0:y1, x0:x1].astype(np.float64)
    p = pintado[y0:y1, x0:x1]

    dentro = cv2.distanceTransform(p, cv2.DIST_L2, 5)  # hacia el centro del trazo
    fuera = cv2.distanceTransform(1 - p, cv2.DIST_L2, 5)  # distancia al trazo
    nucleo = dentro > grosor * NUCLEO_TRAZO
    if not nucleo.any():
        nucleo = p == 1
    lejos = fuera > margen
    trimap = np.full(a.shape, 0.5)
    if quitar:
        trimap[(a > 0.95) & lejos] = 1  # persona segura, lejos del trazo
        trimap[a < 0.05] = 0
        trimap[nucleo] = 0
    else:
        # Al recuperar TODO lo pintado lo decide el color: sobre pelitos sueltos
        # casi todo el trazo es fondo, con unas pocas hebras; si el centro fuera
        # "persona segura" volveria el fondo entre ellas (probado: volvia una
        # mancha del cuadro claro que habia detras)
        trimap[a > 0.95] = 1
        trimap[(a < 0.05) & lejos] = 0  # fondo seguro, lejos del trazo
    ajustada = np.clip(estimate_alpha_cf(rgb[y0:y1, x0:x1].astype(np.float64), trimap), 0, 1)

    peso = np.clip(1 - (fuera - margen) / margen, 0, 1)  # 1 en el trazo, 0 lejos
    cambio = np.minimum(a, ajustada) if quitar else np.maximum(a, ajustada)
    nueva = alfa.astype(np.float64).copy()
    nueva[y0:y1, x0:x1] = a * (1 - peso) + cambio * peso
    return nueva


def aplicar_pinceladas(
    alfa: np.ndarray, rgb: np.ndarray, pinceladas: list[tuple[bool, np.ndarray]]
) -> np.ndarray:
    """Aplica en orden cada (quitar, zonas) del pincel (ver ajustar_zona_pintada):
    un trazo posterior corrige a uno anterior."""
    for quitar, zonas in pinceladas:
        alfa = ajustar_zona_pintada(alfa, rgb, zonas, quitar)
    return alfa


def quitar_fondo(
    imagen: Image.Image,
    color: str | tuple[int, int, int] = "white",
    mechones: bool = False,
    pinceladas: list[tuple[bool, Image.Image]] | None = None,
) -> Image.Image:
    """
    Quita el fondo de 'imagen' y lo reemplaza por un color solido ('color':
    nombre, "#RRGGBB" o (r, g, b); blanco si no se indica).
    Devuelve una imagen RGB nueva del mismo tamano (no modifica la original).

    En el borde (pelo, orejas) cada pixel es una mezcla de persona y fondo
    original; si solo se mezcla con el color nuevo queda un halo del color del
    fondo viejo. Por eso primero se estima el color "puro" de la persona en esos
    pixeles (estimate_foreground_ml) y recien ese color se mezcla con el nuevo.
    mechones=True ademas quita los mechones sueltos (ver suavizar_mechones).
    pinceladas = lo pintado con el pincel, en orden: (quitar, zonas) con las
    zonas de cualquier tamano (se ajustan al de 'imagen'; ver ajustar_zona_pintada).
    """
    from pymatting import estimate_foreground_ml
    from rembg import remove

    from src.core.imagen import detectar_rostro

    if isinstance(color, str):
        color = ImageColor.getrgb(color)
    mascara = remove(imagen, session=_obtener_sesion(MODELO_FONDO), only_mask=True)
    alfa = np.asarray(mascara, dtype=np.float64)[..., None] / 255
    rgb = np.asarray(imagen.convert("RGB"), dtype=np.float64) / 255
    if pinceladas:
        ajustadas = [
            (quitar, np.asarray(z.convert("L").resize(imagen.size, Image.Resampling.BILINEAR), dtype=np.float64) / 255)
            for quitar, z in pinceladas
        ]
        alfa = aplicar_pinceladas(alfa[..., 0], rgb, ajustadas)[..., None]
    color_persona = estimate_foreground_ml(rgb, alfa[..., 0])
    if mechones:
        # El color de la persona se estima con la mascara original (completa);
        # los mechones solo se quitan de la mezcla con el fondo
        rostro = detectar_rostro(imagen)
        if rostro is not None:
            alfa = suavizar_mechones(alfa[..., 0], rostro.ojos_y, rostro.ancho)[..., None]
    fondo = np.array(color[:3], dtype=np.float64) / 255
    resultado = color_persona * alfa + fondo * (1 - alfa)
    return Image.fromarray((np.clip(resultado, 0, 1) * 255).round().astype(np.uint8))
