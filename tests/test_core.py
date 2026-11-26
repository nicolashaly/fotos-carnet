"""
Pruebas rapidas de la logica central. Ejecutar desde la raiz del proyecto:
    venv\\Scripts\\python tests\\test_core.py
Usa la foto de ejemplo "astronaut" que trae scikit-image (dependencia de rembg).
"""

import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from PIL import Image
from skimage import data

from src.core.fondo import mascara_persona, quitar_fondo
from src.core.formatos import cargar_formatos, mm_a_px, tamano_px, variante
from src.core.imagen import (
    _coronilla,
    abrir_foto,
    cabeza_mm,
    contar_rostros,
    copias_en_hoja,
    guardar_digital,
    hoja_de_copias,
    medidas_cabeza,
    detectar_rostro,
    encuadre_automatico,
    girar,
    giro_para_enderezar,
    generar_foto,
    guardar_para_imprimir,
    recortar_caja,
)
from src.core.imagen import COLOR_LINEA_CORTE
from src.core.letrero import agregar_letrero, fraccion_banda
from src.utils.rut import formatear_rut, limpiar_texto_rut

ASTRONAUTA = Image.fromarray(data.astronaut())


def test_rut():
    # Mientras se escribe: numeros antes del guion y un numero o K despues
    assert limpiar_texto_rut("12.345.a678-kx") == "12.345.678-K"
    assert limpiar_texto_rut("12345678-9") == "12345678-9"
    assert limpiar_texto_rut("12345678-99") == "12345678-9"  # un solo digito verificador
    assert limpiar_texto_rut("12k345") == "12345"  # la K solo va al final
    assert limpiar_texto_rut("12345678k") == "12345678K"
    assert limpiar_texto_rut("hola") == ""
    # Formato para el letrero, sin validar el digito (se imprime lo que se escribio)
    assert formatear_rut("123456785") == "12.345.678-5"
    assert formatear_rut("12.345.678-k") == "12.345.678-K"
    assert formatear_rut("31782786-K") == "31.782.786-K"


def test_deteccion_estable_en_alta_resolucion():
    base = detectar_rostro(ASTRONAUTA)
    assert base is not None
    for lado in (1500, 3000, 4500):
        r = detectar_rostro(ASTRONAUTA.resize((lado, lado)))
        k = lado / ASTRONAUTA.width
        assert abs(r.ojos_x / k - base.ojos_x) < 4 and abs(r.ojos_y / k - base.ojos_y) < 4, lado


def test_inclinacion_precisa_y_enderezado():
    # La astronauta tiene la cabeza ladeada ~3 grados. Girando la foto una
    # cantidad conocida, la inclinacion medida debe cambiar exactamente eso.
    foto = ASTRONAUTA.resize((1500, 1500))
    base = detectar_rostro(foto).inclinacion
    for giro in (-8, -4, 4, 8):
        girada = foto.rotate(giro, fillcolor="white", resample=Image.Resampling.BICUBIC)
        assert abs(detectar_rostro(girada).inclinacion + giro - base) < 0.5, giro

    ladeada = foto.rotate(-7, fillcolor="white", resample=Image.Resampling.BICUBIC)
    rostro = detectar_rostro(ladeada)
    derecha = girar(ladeada, giro_para_enderezar(rostro), (rostro.ojos_x, rostro.ojos_y))
    assert abs(detectar_rostro(derecha).inclinacion) < 0.7


def test_encuadre_respeta_formato():
    foto = ASTRONAUTA.resize((2000, 2000))
    rostro = detectar_rostro(foto)
    mascara = mascara_persona(foto)
    for clave, n_lineas in (("pasaporte_us", 0), ("carnet_chileno", 3), ("pasaporte_canada", 0), ("pasaporte_chile", 0), ("visa_chile", 0), ("visa_espana", 0),
                            ("schengen_ue", 0), ("reino_unido", 0), ("visa_china", 0),
                            ("visa_china_digital", 0), ("pasaporte_us_digital", 0)):
        formato = cargar_formatos()[clave]
        ancho_px, alto_px = tamano_px(formato)
        banda = fraccion_banda(n_lineas)
        izq, arriba, der, abajo = encuadre_automatico(
            foto, rostro, mascara, ancho_px / alto_px, formato, banda
        )
        assert abs((der - izq) / (abajo - arriba) - ancho_px / alto_px) < 1e-6
        assert abs((izq + der) / 2 - rostro.ojos_x) < 1e-6  # centrado en los ojos
        alto_visible = (abajo - arriba) * (1 - banda)
        coronilla, menton = medidas_cabeza(rostro, mascara)
        assert abs((coronilla - arriba) / alto_visible - formato["margen_superior"]) < 1e-6
        assert abs((menton - coronilla) / alto_visible - formato["altura_cabeza"]) < 1e-6
        if "cabeza_mm" in formato:  # requisito oficial en mm (ej. Canada: 31 a 36)
            minimo, maximo = formato["cabeza_mm"]
            caja = (izq, arriba, der, abajo)
            assert minimo <= cabeza_mm(medidas_cabeza(rostro, mascara), caja, formato) <= maximo


def test_tamanos_de_carnet():
    foto = ASTRONAUTA.resize((2000, 2000))
    rostro, mascara = detectar_rostro(foto), mascara_persona(foto)
    carnet = cargar_formatos()["carnet_chileno"]

    def cabeza(formato, n_lineas):
        ancho_px, alto_px = tamano_px(formato)
        caja = encuadre_automatico(
            foto, rostro, mascara, ancho_px / alto_px, formato, fraccion_banda(n_lineas)
        )
        return cabeza_mm(medidas_cabeza(rostro, mascara), caja, formato), caja

    # Sin letrero la cabeza mide lo mismo que con letrero (no se agranda)
    con, _ = cabeza(variante(carnet, 3.5, 4.5), 3)
    sin, _ = cabeza(variante(carnet, 3.5, 4.5, con_datos=False), 0)
    assert abs(con - sin) < 0.01, (con, sin)

    # Formato muy angosto: la cara no ocupa mas del 75% del ancho
    _, caja = cabeza(variante(carnet, 1.5, 4.5), 3)
    assert rostro.ancho / (caja[2] - caja[0]) <= 0.75 + 1e-9


def test_letrero_se_adapta_al_recuadro():
    import numpy as np

    largo = ["MARIA JOSEFINA DE LOS ANGELES", "GONZALEZ ETCHEVERRY", "12.345.678-5"]
    corto = ["ANA", "SOTO", "11.111.111-1"]
    foto = Image.new("RGB", (614, 756), "gray")

    def texto(lineas, fraccion):
        """(alto, ancho) del bloque de texto; verifica que quede dentro del recuadro."""
        con = np.asarray(agregar_letrero(foto, lineas, fraccion).convert("L"))
        blancos = np.argwhere(con > 200)  # pixeles del texto
        arriba = round(756 * (1 - fraccion))
        assert blancos[:, 0].min() > arriba and blancos[:, 0].max() < 755
        assert blancos[:, 1].min() > 0 and blancos[:, 1].max() < 613
        return np.ptp(blancos[:, 0]), np.ptp(blancos[:, 1])

    # Nombres cortos: recuadro mas alto -> letra mas grande
    assert texto(corto, 0.30)[0] > texto(corto, 0.18)[0] * 1.5
    # Nombre largo: la letra la limita el ancho y lo aprovecha casi entero
    for fraccion in (0.18, 0.30, 0.45):
        assert texto(largo, fraccion)[1] > 614 * 0.85


def test_suavizar_mechones():
    import numpy as np

    from src.core.fondo import suavizar_mechones

    alfa = np.zeros((400, 400))
    yy, xx = np.mgrid[:400, :400]
    alfa[(yy - 220) ** 2 + (xx - 200) ** 2 < 120**2] = 1  # "cabeza" (ancho de cara ~160)
    alfa[60:110, 198:203] = 1  # mechon delgado que sobresale arriba
    alfa[300:380, 318:323] = 1  # mechon delgado bajo los ojos (no se toca)
    alfa[0:200, 0:30] = 1  # pelo que sigue fuera del recorte, pegado al borde
    alfa[90:115, 110:170] = 1  # lobulo ancho de pelo ondulado: sobresale pero no es mechon
    alfa[40:42, 300:302] = 1  # motita suelta lejos del pelo
    ojos_y, ancho_cara = 240, 160
    nueva = suavizar_mechones(alfa, ojos_y, ancho_cara)

    assert nueva[60:95, 199:202].max() < 0.1  # el mechon de arriba desaparece (la union se difumina)
    assert nueva[93:112, 125:160].min() > 0.99  # el lobulo ancho queda
    assert nueva[40:42, 300:302].max() < 0.1  # la motita no es mechon, pero si pelito suelto
    assert nueva[310:370, 319:322].min() > 0.99  # el de abajo queda igual
    assert nueva[5:195, 0:20].min() > 0.99  # el pelo en el borde no se confunde con mechon
    assert nueva[115:320, 160:240].min() > 0.99  # la masa de la cabeza queda intacta


def test_quitar_pelitos():
    import numpy as np

    from src.core.fondo import quitar_pelitos

    yy, xx = np.mgrid[:400, :400]
    cabeza = np.zeros((400, 400))
    cabeza[(yy - 220) ** 2 + (xx - 200) ** 2 < 120**2] = 1
    ojos_y, ancho_cara = 240, 160

    # Pelo liso con dos hebras sueltas semitransparentes que se escapan arriba
    alfa = cabeza.copy()
    alfa[60:100, 150:152] = 0.6
    alfa[70:100, 250:252] = 0.6
    nueva = quitar_pelitos(alfa, ojos_y, ancho_cara)
    assert nueva[60:90, 150:152].max() < 0.05 and nueva[70:90, 250:252].max() < 0.05
    assert nueva[110:400, :].min() >= cabeza[110:400, :].min()  # la cabeza no se toca
    assert np.abs(nueva - alfa)[105:, :].max() < 0.05  # cerca del borde y bajo los ojos, igual

    # Pelo rizado: hebras por todo el contorno (es la textura del pelo): no se toca
    rizado = cabeza.copy()
    for angulo in np.linspace(np.pi * 1.05, np.pi * 1.95, 40):
        for r in range(120, 150):
            y, x = int(220 + r * np.sin(angulo)), int(200 + r * np.cos(angulo))
            rizado[y:y + 2, x:x + 2] = 0.7
    assert np.array_equal(quitar_pelitos(rizado, ojos_y, ancho_cara), rizado)


def test_girar_punto_coincide_con_girar():
    import numpy as np

    from src.core.imagen import girar_punto

    lienzo = Image.new("L", (300, 200), 0)
    lienzo.putpixel((230, 60), 255)  # punto a la derecha y arriba del centro
    centro = (140.0, 110.0)
    for grados in (9.0, -14.0):
        girada = np.asarray(girar(lienzo, grados, centro, relleno=0), dtype=float)
        ys, xs = np.nonzero(girada > 0)
        real = (np.average(xs, weights=girada[ys, xs]), np.average(ys, weights=girada[ys, xs]))
        esperado = girar_punto(230, 60, grados, centro)
        assert abs(real[0] - esperado[0]) < 1 and abs(real[1] - esperado[1]) < 1, (grados, real, esperado)
        vuelta = girar_punto(*esperado, grados, centro, inverso=True)
        assert abs(vuelta[0] - 230) < 1e-6 and abs(vuelta[1] - 60) < 1e-6


def test_pincel_quitar_y_recuperar():
    import numpy as np

    from src.core.fondo import ajustar_zona_pintada

    rgb = np.ones((200, 200, 3))  # fondo blanco
    rgb[:, 100:] = (0.35, 0.25, 0.18)  # pelo castano
    rgb[50:150, 60:100] = (0.2, 0.2, 0.2)  # pantalla gris pegada al pelo
    alfa = np.zeros((200, 200))
    alfa[:, 100:] = 1
    alfa[50:150, 60:100] = 1  # el modelo tomo la pantalla como persona
    zonas = np.zeros((200, 200))
    zonas[60:140, 62:108] = 1  # trazo rapido: cubre la pantalla y roza el pelo
    nueva = ajustar_zona_pintada(alfa, rgb, zonas, quitar=True)

    assert nueva[70:130, 70:95].max() < 0.2  # la pantalla se quita
    assert nueva[70:130, 104:107].min() > 0.7  # el pelo que roza el trazo se conserva
    assert nueva[:, 150:].min() > 0.99  # el pelo lejos del trazo no cambia
    assert (nueva <= alfa + 1e-9).all()  # nunca agrega

    # Recuperar: el modelo perdio un mechon castano pegado al pelo
    rgb = np.ones((200, 200, 3))
    rgb[:, 100:] = (0.35, 0.25, 0.18)  # pelo
    rgb[50:150, 70:100] = (0.35, 0.25, 0.18)  # mechon perdido, sobre fondo blanco
    alfa = np.zeros((200, 200))
    alfa[:, 100:] = 1  # el modelo solo dejo el pelo, sin el mechon
    zonas = np.zeros((200, 200))
    zonas[60:140, 64:100] = 1  # trazo rapido: cubre el mechon y roza el fondo
    nueva = ajustar_zona_pintada(alfa, rgb, zonas, quitar=False)
    assert nueva[70:130, 76:96].min() > 0.8  # el mechon vuelve
    assert nueva[70:130, 64:67].max() < 0.3  # el fondo que rozo el trazo no vuelve
    assert nueva[:, :40].max() < 1e-9  # el fondo lejos del trazo no cambia
    assert (nueva >= alfa - 1e-9).all()  # nunca quita


def test_menton():
    # Punta del menton de la astronauta medida a mano con zoom: y = 177.5 (a 512 px).
    # Tamanos de foto de celular (la deteccion trabaja sobre la copia de 800 px)
    for lado in (1500, 3000):
        _, menton = medidas_cabeza(detectar_rostro(ASTRONAUTA.resize((lado, lado))), None)
        assert abs(menton * 512 / lado - 177.5) < 3, lado


def test_iluminacion():
    import math

    import numpy as np

    from src.core.iluminacion import PIEL_MAXIMA, TONO_PIEL_MAX, _a_lab, _piel, corregir_iluminacion

    foto = ASTRONAUTA.resize((1500, 1500))
    r, mascara = detectar_rostro(foto), mascara_persona(foto)
    cara = (r.x, r.y, r.ancho, r.alto)
    x, y, w, h = (round(v) for v in cara)

    def medir(img):
        """(L del lado izquierdo / derecho de la cara, tono de la piel, L de la piel)"""
        lab = _a_lab(img)
        filas = slice(round(y + 0.45 * h), round(y + 0.8 * h))
        izq = lab[filas, round(x + 0.15 * w) : round(x + 0.35 * w), 0].mean()
        der = lab[filas, round(x + 0.65 * w) : round(x + 0.85 * w), 0].mean()
        piel = _piel(lab, cara)
        tono = math.degrees(math.atan2(np.median(piel[:, 2]), np.median(piel[:, 1])))
        return izq / der, tono, np.median(piel[:, 0])

    # Foto mal iluminada: sombra en un costado de la cara, luz amarilla y oscura
    lineal = (np.asarray(foto, dtype=np.float32) / 255) ** 2.2
    sombra = 0.35 + 0.65 * np.clip((np.arange(1500) - r.x) / r.ancho, 0, 1)
    lineal = lineal * sombra[None, :, None] * np.array([1.15, 1.0, 0.75]) * 0.7
    mala = Image.fromarray((np.clip(lineal, 0, 1) ** (1 / 2.2) * 255).round().astype(np.uint8))
    antes, despues = medir(mala), medir(corregir_iluminacion(mala, cara, mascara))
    assert abs(1 - despues[0]) < abs(1 - antes[0]) - 0.04, (antes, despues)  # mas pareja
    assert antes[1] > TONO_PIEL_MAX and despues[1] <= TONO_PIEL_MAX + 0.5  # sin dominante
    # Esta foto esta apenas oscura (el fondo llega a ~87): se aclara poco
    assert despues[2] > antes[2] + 3

    # Foto claramente subexpuesta (ni el fondo pasa de ~70): se aclara bastante,
    # pero la piel no queda lavada
    oscura = Image.fromarray((np.clip(lineal * 0.45, 0, 1) ** (1 / 2.2) * 255).round().astype(np.uint8))
    antes, despues = medir(oscura), medir(corregir_iluminacion(oscura, cara, mascara))
    assert despues[2] > antes[2] + 8 and despues[2] <= PIEL_MAXIMA + 1, (antes, despues)

    # Foto bien iluminada: cambia poco, y lo oscuro que no es piel (el cuello negro
    # del traje) no se aclara
    buena = np.asarray(foto, dtype=np.float32)
    corregida = np.asarray(corregir_iluminacion(foto, cara, mascara), dtype=np.float32)
    assert np.abs(corregida - buena)[y : y + h, x : x + w].mean() < 12
    cuello = (slice(y + round(1.5 * h), y + round(1.9 * h)), slice(x + round(0.3 * w), x + round(0.7 * w)))
    assert abs(corregida[cuello].mean() - buena[cuello].mean()) < 2


def test_fondo_de_color():
    azul = (58, 110, 181)
    for color in ("#3A6EB5", azul):  # acepta "#RRGGBB" y (r, g, b)
        resultado = quitar_fondo(ASTRONAUTA, color=color)
        esquina = resultado.getpixel((5, 5))
        assert all(abs(c - a) <= 3 for c, a in zip(esquina, azul)), esquina
    # La cara no se tine del color del fondo
    cara = zip(resultado.getpixel((250, 130)), ASTRONAUTA.getpixel((250, 130)))
    assert all(abs(a - b) <= 3 for a, b in cara)


def test_color_de_fondo_aceptado():
    from src.core.fondo import COLORES_FONDO, color_aceptado

    formatos = cargar_formatos()
    reino_unido = formatos["reino_unido"]["fondos"]  # blanco hueso o gris claro
    assert color_aceptado("#D9D9D9", reino_unido) and color_aceptado("#f3efe6", reino_unido)
    assert not color_aceptado("#FFFFFF", reino_unido)  # blanco de la lista: no
    assert color_aceptado("#DADADA", reino_unido)  # a mano, casi igual al gris claro: si
    assert not color_aceptado("#78C878", reino_unido)  # verde: no
    assert color_aceptado("#C8102E", formatos["carnet_chileno"].get("fondos"))  # sin exigencia
    # Todos los nombres de 'fondos' existen en la paleta (evita errores de tipeo)
    nombres = {nombre for nombre, _ in COLORES_FONDO}
    for clave, formato in formatos.items():
        assert set(formato.get("fondos", [])) <= nombres, clave


def test_recorte_fuera_de_la_foto_se_rellena_blanco():
    negra = Image.new("RGB", (100, 100), "black")
    r = recortar_caja(negra, (-50, -50, 50, 50), 40, 40, rapido=True)
    assert r.size == (40, 40)
    assert r.getpixel((5, 5)) == (255, 255, 255) and r.getpixel((35, 35)) == (0, 0, 0)


def test_exportacion_completa():
    foto = ASTRONAUTA.resize((2000, 2000))
    formato = cargar_formatos()["carnet_chileno"]
    ancho_px, alto_px = tamano_px(formato)
    caja = encuadre_automatico(
        foto, detectar_rostro(foto), mascara_persona(foto), ancho_px / alto_px, formato
    )
    resultado = generar_foto(foto, caja, ancho_px, alto_px, quitar_fondo)
    assert resultado.size == (ancho_px, alto_px)
    assert min(resultado.getpixel((3, 3))) > 245  # esquina: fondo blanco
    with tempfile.TemporaryDirectory() as carpeta:
        ruta = Path(carpeta) / "salida.jpg"
        guardar_para_imprimir(resultado, str(ruta), formato["dpi"])
        with Image.open(ruta) as guardada:
            assert guardada.info["dpi"] == (600, 600) and guardada.info.get("icc_profile")
        assert abrir_foto(ruta).size == (ancho_px, alto_px)  # reabre con su perfil


def test_hoja_de_copias():
    assert copias_en_hoja(30, 40, "10x15") == (5, 2, True)  # carnet 3x4: 10 copias
    assert copias_en_hoja(51, 51, "10x15") == (2, 2, True)  # EE.UU. 2x2 pulgadas: 4
    formato = variante(cargar_formatos()["carnet_chileno"])
    foto = Image.new("RGB", tamano_px(formato), (200, 30, 30))
    hoja = hoja_de_copias(foto, formato, "10x15")
    assert hoja.size == (mm_a_px(152, 600), mm_a_px(102, 600))
    x0 = (hoja.width - 5 * foto.width) // 2
    y0 = (hoja.height - 2 * foto.height) // 2
    assert hoja.getpixel((x0 + foto.width // 2, y0 + foto.height // 2)) == (200, 30, 30)
    assert hoja.getpixel((x0 + foto.width, y0 + 10)) == COLOR_LINEA_CORTE  # linea de corte


def test_foto_digital_respeta_peso():
    formato = cargar_formatos()["pasaporte_us_digital"]
    assert tamano_px(formato) == (1200, 1200)
    foto = ASTRONAUTA.resize(tamano_px(formato))
    with tempfile.TemporaryDirectory() as carpeta:
        ruta = Path(carpeta) / "digital.jpg"
        peso = guardar_digital(foto, str(ruta), formato["peso_kb"])
        assert ruta.stat().st_size <= 240 * 1024 and peso >= 54
        assert Image.open(ruta).size == (1200, 1200)


def test_contar_rostros():
    foto = ASTRONAUTA.resize((1000, 1000))
    assert contar_rostros(foto) == 1
    doble = Image.new("RGB", (2000, 1000))
    doble.paste(foto, (0, 0)); doble.paste(foto, (1000, 0))
    assert contar_rostros(doble) == 2  # dos personas del mismo tamano
    assert contar_rostros(Image.new("RGB", (500, 500), "white")) == 0


def test_limites_al_abrir_foto():
    import src.core.imagen as imagen

    foto = ASTRONAUTA.resize((2000, 1500))
    limites = (imagen.PIXELES_TRABAJO, imagen.PIXELES_MAXIMOS_FOTO, imagen.PESO_MAXIMO_FOTO_MB)
    with tempfile.TemporaryDirectory() as carpeta:
        ruta = Path(carpeta) / "grande.jpg"
        foto.save(ruta, quality=90)
        try:
            imagen.PIXELES_TRABAJO = 1_000_000  # la foto de 3 MP se reduce a <= 1 MP
            reducida = imagen.abrir_foto(ruta)
            assert reducida.width * reducida.height <= 1_000_000
            assert abs(reducida.width / reducida.height - 2000 / 1500) < 0.01
            imagen.PIXELES_MAXIMOS_FOTO = 2_000_000  # demasiados pixeles: se rechaza sin decodificar
            try:
                imagen.abrir_foto(ruta)
                raise AssertionError("debia rechazar la foto")
            except imagen.FotoInvalida:
                pass
            imagen.PIXELES_MAXIMOS_FOTO = limites[1]
            imagen.PESO_MAXIMO_FOTO_MB = 0.01  # demasiado pesada
            try:
                imagen.abrir_foto(ruta)
                raise AssertionError("debia rechazar la foto")
            except imagen.FotoInvalida:
                pass
        finally:
            imagen.PIXELES_TRABAJO, imagen.PIXELES_MAXIMOS_FOTO, imagen.PESO_MAXIMO_FOTO_MB = limites
        falsa = Path(carpeta) / "falsa.jpg"
        falsa.write_bytes(b"esto no es una foto")
        try:
            imagen.abrir_foto(falsa)  # la extension miente: se detecta por el contenido
            raise AssertionError("debia fallar")
        except OSError:
            pass


def test_validacion_de_formatos():
    import json

    from src.core.formatos import FormatosInvalidos, cargar_formatos_con_errores, errores_formato

    assert cargar_formatos()  # el archivo real es valido
    bueno = dict(cargar_formatos()["schengen_ue"])
    assert errores_formato("x", bueno) == []
    for cambio in ({"dpi": "600"}, {"dpi": 5000}, {"requiere_rutt": True}, {"fondos": ["Verde"]},
                   {"cabeza_mm": [36, 32]}, {"px": [600, 600]}, {"altura_cabeza": 0.8, "margen_superior": 0.3}):
        assert errores_formato("x", bueno | cambio), cambio
    with tempfile.TemporaryDirectory() as carpeta:
        ruta = Path(carpeta) / "formatos.json"
        ruta.write_text(json.dumps({"bueno": bueno, "malo": bueno | {"dpi": "x", "nombre": "Otro"}}), encoding="utf-8")
        validos, errores = cargar_formatos_con_errores(ruta)
        assert list(validos) == ["bueno"] and len(errores) == 1  # el malo se omite, con su error
        ruta.write_text('{"a": {"nombre": "A",}}', encoding="utf-8")  # error de tipeo en el JSON
        try:
            cargar_formatos_con_errores(ruta)
            raise AssertionError("debia fallar")
        except FormatosInvalidos as error:
            assert "línea 1" in str(error)


if __name__ == "__main__":
    for nombre, prueba in list(globals().items()):
        if nombre.startswith("test_"):
            prueba()
            print("ok", nombre)
