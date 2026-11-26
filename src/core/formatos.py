"""
Carga y utilidades para los formatos definidos en config/formatos.json.

Cada formato define el tamano fisico final (en mm) y el DPI de impresion.
Agregar un formato nuevo = agregar una entrada en el JSON, sin tocar este archivo.

Claves de encuadre (fracciones del alto VISIBLE, o sea sin la franja del letrero):
  - altura_cabeza: cuanto mide la cabeza de la coronilla al menton.
    Ej. pasaporte EE.UU. exige entre 50% y 69% -> 0.62.
  - margen_superior: espacio libre entre el borde superior y el pelo.
  Para un requisito oficial en mm: altura_cabeza = mm de cabeza / alto_mm.
  Ej. Canada (cabeza 31-36 mm, foto 70 mm): 33.5 / 70 = 0.479.

Claves opcionales:
  - cabeza_mm: [minimo, maximo] exigidos de coronilla a menton, en mm. La app
    muestra la medida en vivo y avisa al exportar si queda fuera del rango.
  - tamanos_cm: lista de [ancho, alto] en cm para elegir en la app (el primero
    es el que viene seleccionado); reemplazan ancho_mm/alto_mm.
  - tamano_personalizado: true agrega la opcion de escribir ancho y alto a mano.
  - datos_opcionales: true permite quitar el letrero de nombre/RUT.
    (El encuadre se adapta solo a cualquier tamano: altura_cabeza y
    margen_superior son proporciones, no medidas fijas.)
  - fondos: colores de fondo que acepta el organismo, por nombre (los de
    COLORES_FONDO en src/core/fondo.py), ej. ["Blanco hueso", "Gris claro"].
    La app avisa si se elige otro. Sin esta clave, cualquier color sirve.
  - sin_edicion: true si el organismo prohibe fotos editadas (ej. Canada
    rechaza fotos con el fondo cambiado o retocadas con IA). Desactiva quitar
    el fondo y girar la foto; solo se permite recortar y redimensionar.
  - px: [ancho, alto] en pixeles para fotos digitales (tramites en linea):
    reemplaza el tamano que saldria de ancho_mm/alto_mm y dpi (que quedan solo
    como proporcion nominal).
  - peso_kb: [minimo, maximo] del archivo digital; la app ajusta la compresion
    del JPEG para que quede dentro.
"""

import json
from pathlib import Path

from src.core.letrero import fraccion_banda

# Carpeta raiz del proyecto (dos niveles arriba de este archivo: src/core/ -> raiz)
RAIZ_PROYECTO = Path(__file__).resolve().parent.parent.parent
RUTA_FORMATOS_DEFAULT = RAIZ_PROYECTO / "config" / "formatos.json"


class FormatosInvalidos(ValueError):
    """config/formatos.json no se puede usar. El mensaje dice donde esta el error."""


_BOOLEANAS = ("requiere_nombre", "requiere_rut", "tamano_personalizado", "datos_opcionales", "sin_edicion")
# Rangos razonables: atajan errores de tipeo (ej. 600 en vez de 60 mm)
_RANGOS = {
    "ancho_mm": (5, 300),
    "alto_mm": (5, 300),
    "dpi": (72, 1200),
    "altura_cabeza": (0.2, 0.95),
    "margen_superior": (0.0, 0.4),
}
_PARES = {
    # clave: (minimo, maximo, entero, el primero debe ser menor)
    "cabeza_mm": (5, 100, False, True),
    "px": (100, 10000, True, False),
    "peso_kb": (1, 50000, False, True),
}
_CLAVES = {"nombre", "tamanos_cm", "fondos", *_BOOLEANAS, *_RANGOS, *_PARES}


def _es_numero(valor) -> bool:
    return isinstance(valor, (int, float)) and not isinstance(valor, bool)


def errores_formato(clave: str, datos) -> list[str]:
    """Lo que esta mal en un formato de config/formatos.json (lista vacia si nada)."""
    from src.core.fondo import COLORES_FONDO

    if not isinstance(datos, dict):
        return [f"'{clave}': debe ser un objeto {{...}}"]
    errores = []
    for nombre in sorted(set(datos) - _CLAVES):
        errores.append(f"'{clave}': clave desconocida '{nombre}' (¿error de tipeo?)")
    if not isinstance(datos.get("nombre"), str) or not datos.get("nombre", "").strip():
        errores.append(f"'{clave}': falta 'nombre' (texto)")
    for nombre, (minimo, maximo) in _RANGOS.items():
        valor = datos.get(nombre)
        if not _es_numero(valor):
            errores.append(f"'{clave}': falta '{nombre}' o no es un número")
        elif not minimo <= valor <= maximo:
            errores.append(f"'{clave}': '{nombre}' = {valor} fuera de rango ({minimo} a {maximo})")
    if _es_numero(datos.get("dpi")) and not float(datos["dpi"]).is_integer():
        errores.append(f"'{clave}': 'dpi' debe ser un número entero")
    if (_es_numero(datos.get("altura_cabeza")) and _es_numero(datos.get("margen_superior"))
            and datos["altura_cabeza"] + datos["margen_superior"] >= 1):
        errores.append(f"'{clave}': 'altura_cabeza' + 'margen_superior' debe ser menor que 1")
    for nombre in _BOOLEANAS:
        if nombre in datos and not isinstance(datos[nombre], bool):
            errores.append(f"'{clave}': '{nombre}' debe ser true o false")
    for nombre, (minimo, maximo, entero, ordenado) in _PARES.items():
        if nombre not in datos:
            continue
        par = datos[nombre]
        if (not isinstance(par, list) or len(par) != 2 or not all(_es_numero(v) for v in par)
                or not all(minimo <= v <= maximo for v in par)
                or (entero and not all(isinstance(v, int) for v in par))
                or (ordenado and par[0] >= par[1])):
            errores.append(f"'{clave}': '{nombre}' debe ser [a, b] con valores de {minimo} a {maximo}"
                           + (" y a menor que b" if ordenado else ""))
    if ("px" in datos) != ("peso_kb" in datos):
        errores.append(f"'{clave}': los formatos digitales necesitan 'px' y 'peso_kb' juntos")
    if "tamanos_cm" in datos:
        tamanos = datos["tamanos_cm"]
        if (not isinstance(tamanos, list) or not tamanos
                or not all(isinstance(t, list) and len(t) == 2 and all(_es_numero(v) and 1 <= v <= 30 for v in t)
                           for t in tamanos)):
            errores.append(f"'{clave}': 'tamanos_cm' debe ser una lista de [ancho, alto] en cm (1 a 30)")
    if "fondos" in datos:
        conocidos = {nombre for nombre, _ in COLORES_FONDO}
        fondos = datos["fondos"]
        if not isinstance(fondos, list) or not fondos or not all(isinstance(f, str) for f in fondos):
            errores.append(f"'{clave}': 'fondos' debe ser una lista de nombres de color")
        else:
            for f in fondos:
                if f not in conocidos:
                    errores.append(f"'{clave}': color de fondo desconocido '{f}' (válidos: {', '.join(sorted(conocidos))})")
    return errores


def cargar_formatos_con_errores(ruta: Path = RUTA_FORMATOS_DEFAULT) -> tuple[dict, list[str]]:
    """
    Lee el JSON de formatos y lo valida. Devuelve ({clave: datos} de los formatos
    validos, [errores de los que se omitieron]). Lanza FormatosInvalidos si el
    archivo no se puede leer o ningun formato sirve.
    """
    try:
        with open(ruta, encoding="utf-8") as archivo:
            datos = json.load(archivo)
    except OSError:
        raise FormatosInvalidos(f"No se encontró el archivo de formatos ({Path(ruta).name}).") from None
    except json.JSONDecodeError as error:
        raise FormatosInvalidos(
            f"{Path(ruta).name} tiene un error de escritura en la línea {error.lineno}, "
            f"columna {error.colno} ({error.msg})."
        ) from None
    if not isinstance(datos, dict) or not datos:
        raise FormatosInvalidos(f"{Path(ruta).name} debe ser un objeto con al menos un formato.")
    validos, errores, nombres = {}, [], set()
    for clave, formato in datos.items():
        errores_este = errores_formato(clave, formato)
        if not errores_este and formato["nombre"] in nombres:
            errores_este = [f"'{clave}': el nombre '{formato['nombre']}' ya lo usa otro formato"]
        if errores_este:
            errores += errores_este
        else:
            validos[clave] = formato
            nombres.add(formato["nombre"])
    if not validos:
        raise FormatosInvalidos("Ningún formato de " + Path(ruta).name + " es válido:\n" + "\n".join(errores))
    return validos, errores


def cargar_formatos(ruta: Path = RUTA_FORMATOS_DEFAULT) -> dict:
    """Los formatos de config/formatos.json, validados: si alguno tiene un error
    lanza FormatosInvalidos (la app usa cargar_formatos_con_errores, que omite
    solo los formatos con error)."""
    validos, errores = cargar_formatos_con_errores(ruta)
    if errores:
        raise FormatosInvalidos("\n".join(errores))
    return validos


def variante(formato: dict, ancho_cm: float | None = None, alto_cm: float | None = None,
             con_datos: bool = True) -> dict:
    """
    Copia de 'formato' con otro tamano y/o sin el letrero de nombre/RUT.
    Sin letrero, la cabeza conserva el mismo tamano que tendria con letrero (la
    franja que ocupaba pasa a mostrar hombros); si no, como altura_cabeza se mide
    sobre la zona visible, la cabeza quedaria enorme al ganar toda la foto.
    """
    nuevo = dict(formato)
    if ancho_cm is not None:
        nuevo["ancho_mm"], nuevo["alto_mm"] = ancho_cm * 10, alto_cm * 10
    if not con_datos and (formato.get("requiere_nombre") or formato.get("requiere_rut")):
        n_lineas = 2 * formato.get("requiere_nombre", False) + formato.get("requiere_rut", False)
        visible = 1 - fraccion_banda(n_lineas)
        nuevo["requiere_nombre"] = nuevo["requiere_rut"] = False
        nuevo["altura_cabeza"] = formato["altura_cabeza"] * visible
        nuevo["margen_superior"] = formato["margen_superior"] * visible
    return nuevo


def mm_a_px(mm: float, dpi: int) -> int:
    """Convierte milimetros a pixeles segun el DPI (puntos por pulgada). 1 pulgada = 25.4 mm."""
    return round(mm / 25.4 * dpi)


def tamano_px(formato: dict) -> tuple[int, int]:
    """Dado un formato (dict con ancho_mm, alto_mm, dpi), devuelve (ancho_px, alto_px)."""
    if "px" in formato:
        return tuple(formato["px"])
    dpi = formato["dpi"]
    ancho_px = mm_a_px(formato["ancho_mm"], dpi)
    alto_px = mm_a_px(formato["alto_mm"], dpi)
    return ancho_px, alto_px
