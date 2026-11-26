"""
Operaciones sobre la imagen: abrir la foto, detectar el rostro (y enderezarlo),
calcular el encuadre ideal y recortar/redimensionar al tamano exacto de un formato.

Un "encuadre" (caja) es (izquierda, arriba, derecha, abajo) en pixeles de la foto
original, con decimales. Puede salirse de la foto: lo que queda afuera se rellena
de blanco (con el fondo quitado no se nota), asi la cabeza siempre queda en la
posicion correcta aunque la foto venga muy justa.
"""

import io
import math
import os
import tempfile
import threading
from collections.abc import Callable
from pathlib import Path
from typing import NamedTuple

import cv2
import numpy as np
import pillow_heif
from PIL import Image, ImageCms, ImageDraw, ImageFilter, ImageOps

from src.core.formatos import mm_a_px

pillow_heif.register_heif_opener()  # permite abrir fotos .heic de iPhone

# --- Limites para las fotos que se abren ---------------------------------------
# Toda foto se trata como posiblemente danada o enganosa: se rechazan archivos
# enormes y las imagenes de demasiados pixeles (ej. "bombas" de descompresion,
# que pesan poco pero ocupan gigas en memoria) antes de decodificarlas.
PESO_MAXIMO_FOTO_MB = 100  # una foto de 200 MP de celular pesa ~30-60 MB
PIXELES_MAXIMOS_FOTO = 250_000_000  # 250 MP: mas que cualquier camara de celular
# Las fotos mas grandes que esto se reducen al abrirlas: 50 MP sobran para una
# foto de documento (la de 5x7 cm a 600 DPI necesita ~1,4 MP) y evitan que la
# iluminacion y el giro de la foto completa consuman memoria de mas.
PIXELES_TRABAJO = 50_000_000
# Pillow se protege solo con su propio limite: se alinea con el nuestro
Image.MAX_IMAGE_PIXELS = PIXELES_MAXIMOS_FOTO


class FotoInvalida(ValueError):
    """La foto no se puede usar. El mensaje es para el usuario (sin detalles tecnicos)."""

RUTA_MODELO_ROSTROS = (
    Path(__file__).resolve().parent.parent.parent / "models" / "face_detection_yunet_2023mar.onnx"
)

# --- Medidas de la cabeza a partir de los puntos de la cara -------------------
# La punta del menton queda en y + FACTOR_MENTON * alto de la caja de YuNet.
# Medido con zoom en dos caras (sonriendo con boca abierta: 1.048; neutra: 1.009);
# 1.03 deja ~1.5% de error en la altura de la cabeza en ambas. Estimarlo desde
# la boca fallaba mas: al sonreir las comisuras suben (0.86*d vs 0.76*d).
FACTOR_MENTON = 1.03
# La cara (caja de YuNet, sin pelo ni orejas) nunca ocupa mas que esta fraccion
# del ancho de la foto; solo pesa en formatos angostos.
ANCHO_MAXIMO_ROSTRO = 0.75
# 'd' = distancia vertical entre la linea de los ojos y la boca.
# Si no hay mascara de persona (rembg no disponible) se estima la coronilla (borde
# superior del pelo) a esta cantidad de 'd' sobre los ojos.
FACTOR_CORONILLA = 2.1

# La deteccion se hace sobre una copia reducida a este lado maximo (px): es mas
# rapida y el modelo no gana precision con fotos mas grandes.
LADO_MAXIMO_DETECCION = 800
# Ancho (px) al que se lleva la cara para medir ojos y boca con precision
TAMANO_CARA_FINO = 400
# Radio de la parte visible del iris, como fraccion de la distancia entre ojos.
# Calibrado girando fotos de prueba en angulos conocidos: 0.07 da la medicion de
# inclinacion mas estable (0.06 y 0.09 ya son bastante peores).
RADIO_IRIS = 0.07
# Solo se endereza si la cabeza esta ladeada mas que esto (grados). Por encima
# del maximo se asume un error de deteccion y no se toca la foto.
INCLINACION_MINIMA = 1.0
INCLINACION_MAXIMA = 25.0
# Hojas para imprimir varias copias: (ancho, alto) en mm y margen sin imprimir.
# 10x15 va sin margen (los laboratorios de fotos imprimen hasta el borde); A4 deja
# el margen que necesita una impresora de casa.
HOJAS = {"10x15": ((102, 152), 0), "A4": ((210, 297), 5)}
COLOR_LINEA_CORTE = (170, 170, 170)
# -----------------------------------------------------------------------------

_SRGB = ImageCms.createProfile("sRGB")
_detector: cv2.FaceDetectorYN | None = None
_candado_detector = threading.Lock()


class Rostro(NamedTuple):
    """Rostro detectado, en pixeles de la foto."""

    x: float  # caja del rostro
    y: float
    ancho: float
    alto: float
    ojos_x: float  # punto medio entre los dos ojos
    ojos_y: float
    boca_y: float  # altura media de las comisuras de la boca
    inclinacion: float  # grados que esta ladeada la linea de los ojos


def abrir_foto(ruta: str | Path) -> Image.Image:
    """
    Abre una foto (JPG, PNG, BMP, HEIC) y la deja lista para trabajar: RGB,
    rotada segun la orientacion guardada por la camara, con los colores
    convertidos a sRGB (los celulares modernos guardan en Display P3; sin esta
    conversion la foto exportada sale con colores apagados) y con las zonas
    transparentes de los PNG en blanco (si no, salen negras).
    Las fotos de mas de PIXELES_TRABAJO se reducen. Lanza FotoInvalida si el
    archivo pesa o mide de mas (ver los limites al principio del archivo); un
    archivo que no es imagen o esta danado lanza la excepcion de Pillow.
    """
    if Path(ruta).stat().st_size > PESO_MAXIMO_FOTO_MB * 1024 * 1024:
        raise FotoInvalida(f"La foto pesa más de {PESO_MAXIMO_FOTO_MB} MB. Usa una foto más liviana.")
    with Image.open(ruta) as archivo:  # solo lee la cabecera: aun no decodifica
        pixeles = archivo.width * archivo.height
        if pixeles > PIXELES_MAXIMOS_FOTO:
            raise FotoInvalida("La foto es demasiado grande. Usa una foto de menos de 250 megapíxeles.")
        if pixeles > PIXELES_TRABAJO:
            # En JPEG se decodifica directo a menor tamano (rapido y con poca memoria)
            k = math.sqrt(PIXELES_TRABAJO / pixeles)
            archivo.draft("RGB", (round(archivo.width * k), round(archivo.height * k)))
        imagen = _foto_lista(archivo)
    if imagen.width * imagen.height > PIXELES_TRABAJO:
        k = math.sqrt(PIXELES_TRABAJO / (imagen.width * imagen.height))
        imagen = imagen.resize((int(imagen.width * k), int(imagen.height * k)), Image.Resampling.LANCZOS)
    return imagen


def _foto_lista(archivo: Image.Image) -> Image.Image:
    """Rotacion segun la camara, colores en sRGB y transparencias en blanco."""
    perfil = archivo.info.get("icc_profile")
    # exif_transpose corrige la rotacion si la foto viene de un celular/camara
    # que guarda la orientacion como metadata en vez de rotar los pixeles.
    imagen = ImageOps.exif_transpose(archivo)

    if perfil and imagen.mode in ("RGB", "CMYK"):
        try:
            origen = ImageCms.ImageCmsProfile(io.BytesIO(perfil))
            return ImageCms.profileToProfile(imagen, origen, _SRGB, outputMode="RGB")
        except (ImageCms.PyCMSError, OSError):
            pass  # perfil danado: se usa la foto tal cual

    if imagen.mode in ("RGBA", "LA", "P"):
        imagen = imagen.convert("RGBA")
        fondo = Image.new("RGB", imagen.size, "white")
        fondo.paste(imagen, mask=imagen.getchannel("A"))
        return fondo
    return imagen.convert("RGB")


def _obtener_detector() -> cv2.FaceDetectorYN:
    """Carga (una sola vez) el detector de rostros YuNet (red neuronal de OpenCV)."""
    global _detector
    if _detector is None:
        _detector = cv2.FaceDetectorYN.create(str(RUTA_MODELO_ROSTROS), "", (320, 320), 0.7)
    return _detector


def _detectar(imagen: Image.Image) -> np.ndarray | None:
    """
    Corre YuNet y devuelve el rostro mas grande (la persona principal) como fila:
    x, y, ancho, alto, ojo der (x, y), ojo izq (x, y), nariz (x, y),
    comisura der (x, y), comisura izq (x, y), confianza. None si no hay rostro.
    """
    rgb = cv2.cvtColor(np.array(imagen.convert("RGB")), cv2.COLOR_RGB2BGR)
    with _candado_detector:
        detector = _obtener_detector()
        detector.setInputSize(imagen.size)
        _, caras = detector.detect(rgb)
    if caras is None or len(caras) == 0:
        return None
    return max(caras, key=lambda f: f[2] * f[3]).astype(np.float64)


# Una cara cuenta como "otra persona" si mide al menos esta fraccion del area de
# la principal (las caras chicas del fondo, ej. un afiche lejano, no cuentan)
AREA_MINIMA_OTRO_ROSTRO = 0.25


def contar_rostros(imagen: Image.Image) -> int:
    """Cuantas caras de tamano comparable a la principal hay en la foto (para
    avisar si hay mas de una persona). 0 si no hay ninguna."""
    escala = min(1.0, LADO_MAXIMO_DETECCION / max(imagen.size))
    reducida = imagen.resize((round(imagen.width * escala), round(imagen.height * escala)))
    rgb = cv2.cvtColor(np.array(reducida.convert("RGB")), cv2.COLOR_RGB2BGR)
    with _candado_detector:
        detector = _obtener_detector()
        detector.setInputSize(reducida.size)
        _, caras = detector.detect(rgb)
    if caras is None or len(caras) == 0:
        return 0
    areas = caras[:, 2] * caras[:, 3]
    return int((areas >= AREA_MINIMA_OTRO_ROSTRO * areas.max()).sum())


def _centro_iris(gris: np.ndarray, ojo_x: float, ojo_y: float, distancia_ojos: float):
    """
    Afina la posicion de un ojo buscando el iris (un disco oscuro) alrededor del
    punto que entrega YuNet, por correlacion con una plantilla circular. Los
    puntos de YuNet se equivocan ~2 grados en la inclinacion; el iris, ~0.2.
    (Buscar solo "lo mas oscuro" no sirve: se engancha en la linea de pestanas.)
    """
    radio = RADIO_IRIS * distancia_ojos  # parte visible del iris (los parpados lo tapan)
    medio_ancho, medio_alto = round(0.25 * distancia_ojos), round(0.20 * distancia_ojos)
    x0, y0 = max(0, round(ojo_x) - medio_ancho), max(0, round(ojo_y) - medio_alto)
    ventana = gris[y0 : round(ojo_y) + medio_alto + 1, x0 : round(ojo_x) + medio_ancho + 1]
    ventana = cv2.GaussianBlur(ventana.astype(np.float32), (0, 0), max(1.0, radio / 4))

    # Plantilla: disco oscuro (0) rodeado de un anillo claro (1); fuera del anillo, neutro
    t = int(np.ceil(1.6 * radio))
    distancia = np.hypot(*np.mgrid[-t : t + 1, -t : t + 1])
    plantilla = np.where(distancia <= radio, 0.0, 1.0).astype(np.float32)
    plantilla[distancia > 1.6 * radio] = 0.5
    if ventana.shape[0] <= plantilla.shape[0] or ventana.shape[1] <= plantilla.shape[1]:
        return ojo_x, ojo_y  # ojo pegado al borde de la foto

    correlacion = cv2.matchTemplate(ventana, plantilla, cv2.TM_CCOEFF_NORMED)
    _, _, _, (mx, my) = cv2.minMaxLoc(correlacion)

    def ajuste_subpixel(a, b, c):  # vertice de la parabola que pasa por 3 puntos
        curvatura = a - 2 * b + c
        return 0.0 if curvatura == 0 else 0.5 * (a - c) / curvatura

    if 0 < mx < correlacion.shape[1] - 1:
        mx += ajuste_subpixel(*correlacion[my, mx - 1 : mx + 2])
    if 0 < my < correlacion.shape[0] - 1:
        my += ajuste_subpixel(*correlacion[my - 1 : my + 2, round(mx)])
    iris_x, iris_y = x0 + mx + t, y0 + my + t

    # Resguardo (lentes, ojos cerrados, reflejos): si el "iris" quedo lejos del
    # punto de YuNet, no es confiable
    if math.hypot(iris_x - ojo_x, iris_y - ojo_y) > 0.2 * distancia_ojos:
        return ojo_x, ojo_y
    return iris_x, iris_y


def detectar_rostro(imagen: Image.Image) -> Rostro | None:
    """
    Busca el rostro principal con YuNet (red neuronal de OpenCV que ademas de la
    caja entrega ojos, nariz y boca). Devuelve None si no encuentra ninguno.

    Dos pasos: (1) ubicar la cara en una copia reducida de la foto y (2) volver a
    detectar sobre un recorte de la cara llevado a tamano fijo (TAMANO_CARA_FINO),
    afinando los ojos con las pupilas. Asi la precision de los puntos no depende
    del tamano de la foto (con caras chicas YuNet casi no registra la inclinacion).
    """
    escala = min(1.0, LADO_MAXIMO_DETECCION / max(imagen.size))
    reducida = imagen
    if escala < 1.0:
        reducida = imagen.resize(
            (round(imagen.width * escala), round(imagen.height * escala)),
            Image.Resampling.BILINEAR,
        )
    c = _detectar(reducida)
    if c is None:
        return None
    c[:14] /= escala

    # Paso 2: recorte de 3x3 caras alrededor del rostro, con la cara a tamano fijo
    m = c[2]
    izq, arriba = c[0] - m, c[1] - m
    lado = 3 * TAMANO_CARA_FINO
    recorte = recortar_caja(imagen, (izq, arriba, izq + 3 * m, arriba + 3 * m), lado, lado)
    fino = _detectar(recorte)
    ojo1, ojo2 = (c[4], c[5]), (c[6], c[7])
    boca_y = (c[11] + c[13]) / 2
    if fino is not None:
        k = 3 * m / lado  # pixeles del recorte -> pixeles de la foto
        gris = np.array(recorte.convert("L"))
        distancia = math.hypot(fino[6] - fino[4], fino[7] - fino[5])
        p1 = _centro_iris(gris, fino[4], fino[5], distancia)
        p2 = _centro_iris(gris, fino[6], fino[7], distancia)
        ojo1 = (izq + p1[0] * k, arriba + p1[1] * k)
        ojo2 = (izq + p2[0] * k, arriba + p2[1] * k)
        boca_y = arriba + (fino[11] + fino[13]) / 2 * k

    return Rostro(
        x=float(c[0]),
        y=float(c[1]),
        ancho=float(c[2]),
        alto=float(c[3]),
        ojos_x=float(ojo1[0] + ojo2[0]) / 2,
        ojos_y=float(ojo1[1] + ojo2[1]) / 2,
        boca_y=float(boca_y),
        inclinacion=math.degrees(math.atan2(ojo2[1] - ojo1[1], ojo2[0] - ojo1[0])),
    )


def giro_para_enderezar(rostro: Rostro | None) -> float:
    """Grados a girar la foto para que la linea de los ojos quede horizontal,
    como exigen las fotos de documento (0 si no hace falta o no es confiable)."""
    if rostro is None or not (INCLINACION_MINIMA < abs(rostro.inclinacion) < INCLINACION_MAXIMA):
        return 0.0
    return rostro.inclinacion


def girar(
    imagen: Image.Image,
    grados: float,
    centro: tuple[float, float],
    relleno="white",
    rapido: bool = False,
) -> Image.Image:
    """Gira 'imagen' en sentido antihorario alrededor de 'centro' (ej. los ojos,
    asi la cara no se mueve). Las esquinas que quedan vacias se rellenan.
    rapido=True usa interpolacion simple (para la vista previa, ~2 veces mas
    rapida); si no, la de mejor calidad."""
    if grados == 0:
        return imagen
    filtro = Image.Resampling.BILINEAR if rapido else Image.Resampling.BICUBIC
    return imagen.rotate(grados, resample=filtro, center=centro, fillcolor=relleno)


def girar_punto(
    x: float, y: float, grados: float, centro: tuple[float, float], inverso: bool = False
) -> tuple[float, float]:
    """Donde queda el punto (x, y) al girar la foto con girar(grados, centro).
    inverso=True hace lo contrario: de la foto girada a la original."""
    if inverso:
        grados = -grados
    t = math.radians(grados)
    dx, dy = x - centro[0], y - centro[1]
    # Antihorario en pantalla, con el eje y hacia abajo
    return (
        centro[0] + dx * math.cos(t) + dy * math.sin(t),
        centro[1] - dx * math.sin(t) + dy * math.cos(t),
    )


def _coronilla(mascara: Image.Image | None, rostro: Rostro) -> float:
    """
    Fila (y) del borde superior del pelo. Con la mascara de persona se busca el
    primer pixel de persona sobre el rostro (asi sirve igual con pelo corto,
    largo o voluminoso); sin mascara se estima desde los ojos y la boca.
    """
    d = rostro.boca_y - rostro.ojos_y
    estimada = rostro.ojos_y - FACTOR_CORONILLA * d
    if mascara is None:
        return estimada
    # Franja central del rostro, desde arriba de la foto hasta los ojos
    izq = round(rostro.x + rostro.ancho / 4)
    der = round(rostro.x + rostro.ancho * 3 / 4)
    franja = np.array(mascara.crop((izq, 0, der, round(rostro.ojos_y))))
    filas = np.flatnonzero((franja > 128).any(axis=1))
    if len(filas) == 0:
        return estimada
    if filas[0] == 0:
        # El pelo sigue mas alla del borde superior (foto cortada): la coronilla
        # real esta fuera de la foto, usar el borde haria la cabeza demasiado grande
        return min(estimada, 0.0)
    # Resguardo: una mano o un objeto sobre la cabeza no debe achicar la cara
    return max(float(filas[0]), rostro.ojos_y - 3.5 * d)


def medidas_cabeza(rostro: Rostro, mascara: Image.Image | None) -> tuple[float, float]:
    """(coronilla, menton): filas (y) del borde superior del pelo y de la punta
    del menton, en pixeles de la foto."""
    menton = rostro.y + FACTOR_MENTON * rostro.alto
    return _coronilla(mascara, rostro), menton


def cabeza_mm(
    medidas: tuple[float, float], caja: tuple[float, float, float, float], formato: dict
) -> float:
    """Altura de la cabeza (coronilla a menton) en mm en la foto impresa, para
    comparar con requisitos como "entre 31 y 36 mm" (clave 'cabeza_mm')."""
    coronilla, menton = medidas
    return (menton - coronilla) / (caja[3] - caja[1]) * formato["alto_mm"]


def encuadre_automatico(
    imagen: Image.Image,
    rostro: Rostro | None,
    mascara: Image.Image | None,
    proporcion: float,
    formato: dict,
    fraccion_banda: float = 0.0,
) -> tuple[float, float, float, float]:
    """
    Calcula el encuadre ideal para 'formato' (usa sus claves 'altura_cabeza' y
    'margen_superior'). Ambas se miden sobre la zona VISIBLE de la foto, es decir,
    sin la franja del letrero ('fraccion_banda' = parte del alto que ocupa):
      - altura_cabeza: cuanto mide la cabeza (coronilla a menton), ej. 0.62
      - margen_superior: espacio libre sobre el pelo, ej. 0.06
    La cara queda centrada horizontalmente en el punto medio entre los ojos.
    Sin rostro detectado, devuelve el mayor recorte centrado de la foto.
    """
    if rostro is None:
        ancho, alto = imagen.size
        if ancho / alto > proporcion:
            ancho = alto * proporcion
        else:
            alto = ancho / proporcion
        izq, arriba = (imagen.width - ancho) / 2, (imagen.height - alto) / 2
        return (izq, arriba, izq + ancho, arriba + alto)

    coronilla, menton = medidas_cabeza(rostro, mascara)

    alto_visible = (menton - coronilla) / formato["altura_cabeza"]
    # En tamanos muy angostos (ej. uno personalizado de 1,5 x 4 cm) la cara no
    # cabria a lo ancho: se aleja el encuadre lo justo para que entre
    ancho_minimo = rostro.ancho / ANCHO_MAXIMO_ROSTRO
    alto_visible = max(alto_visible, ancho_minimo / proporcion * (1 - fraccion_banda))
    alto = alto_visible / (1 - fraccion_banda)
    ancho = alto * proporcion
    arriba = coronilla - formato["margen_superior"] * alto_visible
    izq = rostro.ojos_x - ancho / 2
    return (izq, arriba, izq + ancho, arriba + alto)


def caja_dentro(
    caja: tuple[float, float, float, float], ancho: int, alto: int
) -> tuple[tuple[float, float, float, float], bool]:
    """
    Desplaza 'caja' (sin cambiar su tamano) para que no se salga de una foto de
    ancho x alto. Devuelve (caja, cabe); si es mas grande que la foto en algun
    sentido no hay como evitar el relleno: se centra en ese sentido y cabe=False.
    """
    izq, arriba, der, abajo = caja
    w, h = der - izq, abajo - arriba
    izq = (ancho - w) / 2 if w > ancho else min(max(izq, 0.0), ancho - w)
    arriba = (alto - h) / 2 if h > alto else min(max(arriba, 0.0), alto - h)
    return (izq, arriba, izq + w, arriba + h), (w <= ancho and h <= alto)


def recortar_caja(
    imagen: Image.Image,
    caja: tuple[float, float, float, float],
    ancho_px: int,
    alto_px: int,
    relleno="white",
    rapido: bool = False,
) -> Image.Image:
    """
    Recorta 'caja' de 'imagen' y la deja EXACTAMENTE de ancho_px x alto_px.
    Lo que la caja tenga fuera de la foto se rellena con 'relleno'.
    rapido=True usa interpolacion simple (para la vista previa); si no, la de
    mejor calidad.
    """
    izq, arriba, der, abajo = caja
    escala = ancho_px / (der - izq)
    lienzo = Image.new(imagen.mode, (ancho_px, alto_px), relleno)

    # Parte de la caja que cae dentro de la foto
    x0, y0 = max(izq, 0), max(arriba, 0)
    x1, y1 = min(der, imagen.width), min(abajo, imagen.height)
    d0 = (round((x0 - izq) * escala), round((y0 - arriba) * escala))
    d1 = (round((x1 - izq) * escala), round((y1 - arriba) * escala))
    if d1[0] > d0[0] and d1[1] > d0[1]:
        filtro = Image.Resampling.BILINEAR if rapido else Image.Resampling.LANCZOS
        parte = imagen.resize((d1[0] - d0[0], d1[1] - d0[1]), filtro, box=(x0, y0, x1, y1))
        lienzo.paste(parte, d0)
    return lienzo


def ampliacion(caja: tuple[float, float, float, float], ancho_px: int) -> float:
    """Cuantas veces se agranda la foto original para llenar el formato
    (mayor a 1 = se inventan pixeles y el resultado pierde nitidez)."""
    return ancho_px / (caja[2] - caja[0])


def generar_foto(
    imagen: Image.Image,
    caja: tuple[float, float, float, float],
    ancho_px: int,
    alto_px: int,
    procesar: Callable[[Image.Image], Image.Image] | None = None,
    *,
    sin_edicion: bool = False,
) -> Image.Image:
    """
    Recorta 'caja' al tamano final aplicando 'procesar' (ej. quitar el fondo).
    El proceso se hace al doble de resolucion (si la foto la tiene) y recien
    despues se reduce: asi los bordes del recorte (pelo, orejas) quedan mas
    suaves. Al final aplica un enfoque leve para compensar el redimensionado.
    sin_edicion=True solo recorta dentro de la imagen y redimensiona, sin enfoque.
    """
    if sin_edicion:
        izq, arriba, der, abajo = caja
        if procesar is not None or not (0 <= izq < der <= imagen.width and 0 <= arriba < abajo <= imagen.height):
            raise FotoInvalida("Este formato solo permite recortar dentro de la foto, sin retoques ni relleno.")
        return recortar_caja(imagen, caja, ancho_px, alto_px)
    factor = 1.0
    if procesar is not None:
        factor = max(1.0, min(2.0, 1 / ampliacion(caja, ancho_px)))
    trabajo = recortar_caja(imagen, caja, round(ancho_px * factor), round(alto_px * factor))
    if procesar is not None:
        trabajo = procesar(trabajo)
    if trabajo.size != (ancho_px, alto_px):
        trabajo = trabajo.resize((ancho_px, alto_px), Image.Resampling.LANCZOS)
    return trabajo.filter(ImageFilter.UnsharpMask(radius=1.2, percent=50, threshold=3))


def validar_destino(ruta_salida: str | Path, ruta_entrada: str | Path | None) -> None:
    """Impide reemplazar la foto fuente, incluso mediante enlaces."""
    if ruta_entrada is None:
        return
    salida, entrada = Path(ruta_salida), Path(ruta_entrada)
    if salida.resolve() == entrada.resolve() or (salida.exists() and entrada.exists() and salida.samefile(entrada)):
        raise FotoInvalida("Elige otro archivo de salida: no se puede sobrescribir la foto original.")


def _guardar_atomico(datos: bytes, ruta_salida: str | Path, ruta_entrada: str | Path | None) -> None:
    validar_destino(ruta_salida, ruta_entrada)
    destino = Path(ruta_salida)
    temporal = None
    try:
        with tempfile.NamedTemporaryFile(dir=destino.parent, prefix=".foto-", suffix=".tmp", delete=False) as archivo:
            temporal = Path(archivo.name)
            archivo.write(datos)
            archivo.flush()
            os.fsync(archivo.fileno())
        validar_destino(destino, ruta_entrada)
        os.replace(temporal, destino)
    finally:
        if temporal is not None:
            temporal.unlink(missing_ok=True)


def guardar_para_imprimir(imagen: Image.Image, ruta_salida: str, dpi: int,
                         *, ruta_entrada: str | Path | None = None) -> None:
    """Guarda la imagen en maxima calidad, incluyendo el DPI (para que imprima al
    tamano fisico correcto) y el perfil de color sRGB (para que otros programas
    e impresoras interpreten bien los colores)."""
    validar_destino(ruta_salida, ruta_entrada)
    formato = Image.registered_extensions().get(Path(ruta_salida).suffix.lower())
    if formato is None:
        raise FotoInvalida("Usa una extensión de imagen válida para guardar la foto.")
    buffer = io.BytesIO()
    imagen.convert("RGB").save(
        buffer, formato,
        dpi=(dpi, dpi),
        quality=95,
        subsampling=0,
        icc_profile=ImageCms.ImageCmsProfile(_SRGB).tobytes(),
    )
    _guardar_atomico(buffer.getvalue(), ruta_salida, ruta_entrada)


def copias_en_hoja(ancho_mm: float, alto_mm: float, hoja: str) -> tuple[int, int, bool]:
    """(columnas, filas, apaisada): cuantas fotos caben en la hoja, probando la
    hoja vertical y apaisada (las fotos nunca se giran)."""
    (lado_a, lado_b), margen = HOJAS[hoja]
    opciones = []
    for apaisada in (False, True):
        ancho, alto = (lado_b, lado_a) if apaisada else (lado_a, lado_b)
        columnas = int((ancho - 2 * margen) // ancho_mm)
        filas = int((alto - 2 * margen) // alto_mm)
        opciones.append((columnas * filas, columnas, filas, apaisada))
    _, columnas, filas, apaisada = max(opciones)
    return columnas, filas, apaisada


def hoja_de_copias(foto: Image.Image, formato: dict, hoja: str) -> Image.Image:
    """Hoja con todas las copias de 'foto' que caben, juntas y centradas, con
    lineas de corte de borde a borde entre ellas (para cortar con guillotina)."""
    columnas, filas, apaisada = copias_en_hoja(formato["ancho_mm"], formato["alto_mm"], hoja)
    (lado_a, lado_b), _ = HOJAS[hoja]
    ancho_mm, alto_mm = (lado_b, lado_a) if apaisada else (lado_a, lado_b)
    dpi = formato["dpi"]
    hoja_img = Image.new("RGB", (mm_a_px(ancho_mm, dpi), mm_a_px(alto_mm, dpi)), "white")
    x0 = (hoja_img.width - columnas * foto.width) // 2
    y0 = (hoja_img.height - filas * foto.height) // 2
    for fila in range(filas):
        for columna in range(columnas):
            hoja_img.paste(foto, (x0 + columna * foto.width, y0 + fila * foto.height))
    dibujo = ImageDraw.Draw(hoja_img)
    grosor = max(1, round(dpi / 300))  # ~0,08 mm: se ve pero casi no come foto
    for columna in range(columnas + 1):
        x = x0 + columna * foto.width
        dibujo.line([(x, 0), (x, hoja_img.height)], fill=COLOR_LINEA_CORTE, width=grosor)
    for fila in range(filas + 1):
        y = y0 + fila * foto.height
        dibujo.line([(0, y), (hoja_img.width, y)], fill=COLOR_LINEA_CORTE, width=grosor)
    return hoja_img


def guardar_digital(imagen: Image.Image, ruta_salida: str, peso_kb: tuple[float, float],
                    *, ruta_entrada: str | Path | None = None) -> int:
    """Guarda el JPEG en el rango exigido, o falla sin reemplazar el destino.
    Devuelve el peso redondeado en KB solo para mostrarlo al usuario."""
    validar_destino(ruta_salida, ruta_entrada)
    minimo, maximo = peso_kb
    if not (0 < minimo < maximo < math.inf):
        raise FotoInvalida("El rango de peso digital no es válido.")
    imagen = imagen.convert("RGB")
    perfil = ImageCms.ImageCmsProfile(_SRGB).tobytes()

    def comprimir(calidad: int) -> bytes:
        buffer = io.BytesIO()
        imagen.save(buffer, "JPEG", quality=calidad, dpi=(300, 300), icc_profile=perfil)
        return buffer.getvalue()

    bajo, alto = 20, 95  # busqueda binaria de la calidad mas alta que cabe
    mejor = None
    while bajo <= alto:
        medio = (bajo + alto) // 2
        datos = comprimir(medio)
        if len(datos) <= maximo * 1024:
            mejor, bajo = datos, medio + 1
        else:
            alto = medio - 1
    if mejor is not None and len(mejor) < minimo * 1024:
        # Foto muy lisa (ej. mucho fondo blanco): ni con calidad 95 llega al peso
        # minimo. Ultimo intento a calidad maxima antes de rechazarla.
        maxima = comprimir(100)
        if minimo * 1024 <= len(maxima) <= maximo * 1024:
            mejor = maxima
    if mejor is None or len(mejor) < minimo * 1024:
        raise FotoInvalida(f"No se puede obtener un JPEG de {minimo:g}–{maximo:g} KB con esta foto. No se guardó el archivo.")
    _guardar_atomico(mejor, ruta_salida, ruta_entrada)
    return round(len(mejor) / 1024)
