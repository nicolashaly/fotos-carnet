"""Punto de entrada de la aplicacion."""

import os
import sys
from pathlib import Path

if getattr(sys, "frozen", False):
    # Version empaquetada (.exe): todo queda junto al ejecutable, asi la carpeta
    # es portable. Los modelos de fondo se descargan una vez a 'modelos' y
    # numba (que usa pymatting) guarda su cache compilado en 'cache'.
    CARPETA_APP = Path(sys.executable).parent
    os.environ.setdefault("REMBG_HOME", str(CARPETA_APP / "modelos"))
    os.environ.setdefault("NUMBA_CACHE_DIR", str(CARPETA_APP / "cache"))
    # Sin consola, sys.stdout/stderr son None y cualquier libreria que escriba
    # (ej. la barra de progreso al descargar un modelo) hace caer la app
    if sys.stdout is None:
        sys.stdout = open(os.devnull, "w", encoding="utf-8")
    if sys.stderr is None:
        sys.stderr = open(os.devnull, "w", encoding="utf-8")


def _autoprueba(entrada: str, salida: str) -> int:
    """
    Genera una foto carnet completa sin abrir la ventana (para verificar que el
    .exe empaquetado funciona: deteccion, fondo, letrero y guardado).
    Uso: FOTOS_CARNET_AUTOPRUEBA="foto.jpg|salida.jpg" FotosCarnet.exe
    """
    from src.core.fondo import mascara_persona, quitar_fondo
    from src.core.formatos import cargar_formatos, tamano_px
    from src.core.imagen import (
        abrir_foto, detectar_rostro, encuadre_automatico, generar_foto, guardar_para_imprimir,
        validar_destino,
    )
    from src.core.letrero import agregar_letrero, fraccion_banda

    validar_destino(salida, entrada)
    formato = cargar_formatos()["carnet_chileno"]
    ancho, alto = tamano_px(formato)
    foto = abrir_foto(entrada)
    rostro = detectar_rostro(foto)
    lineas = ["NOMBRES", "APELLIDOS", "12.345.678-5"]
    caja = encuadre_automatico(
        foto, rostro, mascara_persona(foto), ancho / alto, formato, fraccion_banda(len(lineas))
    )
    resultado = agregar_letrero(generar_foto(foto, caja, ancho, alto, quitar_fondo), lineas)
    guardar_para_imprimir(resultado, salida, formato["dpi"], ruta_entrada=entrada)
    return 0 if rostro is not None else 1


if __name__ == "__main__":
    if os.environ.get("FOTOS_CARNET_AUTOPRUEBA"):
        entrada, salida = os.environ["FOTOS_CARNET_AUTOPRUEBA"].split("|")
        sys.exit(_autoprueba(entrada, salida))

    from src.gui.app import iniciar

    iniciar()
