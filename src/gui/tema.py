"""
Sistema visual de la interfaz: colores, tipografia, espaciado, iconos y los
estilos de boton. Todo color o fuente de la interfaz sale de aca: para cambiar
el tema basta con tocar este archivo.

Paleta inspirada en la fotografia clasica (amarillo calido, rojo y neutros
crema), con identidad propia: el amarillo marca lo activo y la accion
principal; el rojo solo errores y acciones destructivas.
"""

from functools import cache
from pathlib import Path

import customtkinter as ctk
from PIL import Image, ImageDraw, ImageFont

# --- Colores -----------------------------------------------------------------
COLOR = {
    "fondo": "#F7F5EF",  # fondo de la ventana (crema)
    "superficie": "#FFFFFF",  # paneles
    "lienzo": "#EDEAE2",  # area de la vista previa (neutro, la foto resalta)
    "campo": "#F1EEE6",  # fondo de selectores y campos sobre superficie blanca
    "amarillo": "#F2C94C",  # principal
    "amarillo_activo": "#E8B800",  # hover / presionado / indicador
    "amarillo_suave": "#FBF1D1",  # seleccion suave (paso activo, herramienta activa)
    "rojo": "#C92A22",  # error / destructivo
    "rojo_suave": "#F9E3E1",
    "texto": "#171717",
    "texto_2": "#6B6B67",  # secundario
    "texto_3": "#A6A39B",  # deshabilitado / pistas
    "borde": "#E3E0D7",  # separadores
    "borde_control": "#CFCABE",  # contorno de botones y campos (se distinguen del blanco)
    "riel": "#B4AFA3",  # contorno de casillas sin marcar
    "hover": "#E9E5DA",  # hover de botones secundarios y selectores
    "verde": "#2E7D4F",  # exito (sobrio, solo cuando hace falta)
    "verde_suave": "#E4F1E8",
    "ambar": "#9A6700",  # advertencia (texto)
    "ambar_suave": "#FBF1D1",
}

# --- Tipografia (Segoe UI: la de Windows, moderna y legible) ----------------
FAMILIA = "Segoe UI"
FAMILIA_SEMIBOLD = "Segoe UI Semibold"
TIPOS = {
    # nombre: (familia, tamano, peso)
    "app": (FAMILIA_SEMIBOLD, 17, "normal"),  # nombre de la aplicacion
    "titulo": (FAMILIA_SEMIBOLD, 22, "normal"),  # pantalla inicial / ficha del formato
    "seccion": (FAMILIA_SEMIBOLD, 14, "normal"),  # titulo de seccion del inspector
    "label": (FAMILIA, 13, "normal"),
    "label_fuerte": (FAMILIA_SEMIBOLD, 13, "normal"),
    "boton": (FAMILIA_SEMIBOLD, 13, "normal"),
    "boton_grande": (FAMILIA_SEMIBOLD, 14, "normal"),
    "secundario": (FAMILIA, 12, "normal"),
    "ayuda": (FAMILIA, 11, "normal"),  # datos tecnicos, pistas
}

# --- Espaciado y tamanos -----------------------------------------------------
ESPACIO = 8  # unidad base: los margenes son multiplos
RADIO = 8  # esquinas (sin exagerar)
ALTO_BOTON = 36
ALTO_BOTON_GRANDE = 44
LADO_BOTON_ICONO = 32
ANCHO_SIDEBAR = 232
ANCHO_INSPECTOR = 318
TAMANO_MINIMO_VENTANA = (1060, 660)

# --- Iconos (Segoe Fluent Icons de Windows 11, o MDL2 en Windows 10) ---------
# Se dibujan como imagenes para poder combinarlos con texto en los botones.
_FUENTES_ICONOS = [
    Path(r"C:\Windows\Fonts\SegoeIcons.ttf"),
    Path(r"C:\Windows\Fonts\segmdl2.ttf"),
]
ICONOS = {
    "subir": "\ue898",
    "foto": "\ue91b",
    "camara": "\ue722",
    "formato": "\ue7a8",  # recortar
    "ajustar": "\ue713",  # engranaje / ajustes
    "exportar": "\ue74e",  # guardar
    "imprimir": "\ue749",
    "digital": "\ue774",  # mundo (tramite en linea)
    "fondo": "\ue790",  # paleta de colores
    "pincel": "\ue76d",
    "borrador": "\ue75c",
    "luz": "\ue706",
    "texto": "\ue779",  # ficha de datos
    "deshacer": "\ue7a7",
    "rehacer": "\ue7a6",
    "acercar": "\ue8a3",
    "alejar": "\ue71f",
    "ajustar_vista": "\ue9a6",
    "restablecer": "\ue72c",
    "borrar": "\ue74d",
    "check": "\ue73e",
    "error": "\ue783",
    "aviso": "\ue7ba",
    "info": "\ue946",
    "arriba": "\ue70e",
    "abajo": "\ue70d",
    "izquierda": "\ue76b",
    "derecha": "\ue76c",
    "girar_izq": "\ue7ad",  # se espeja para el otro sentido
    "girar_der": "\ue7ad",
    "carpeta": "\ue838",
    "flecha": "\ue72a",  # siguiente
    "recortar": "\ue7a8",
}


@cache
def _ruta_fuente_iconos() -> Path | None:
    return next((r for r in _FUENTES_ICONOS if r.exists()), None)


@cache
def icono(nombre: str, tamano: int = 16, color: str = COLOR["texto"]) -> ctk.CTkImage | None:
    """Icono como imagen de 'tamano' px (logicos). Se dibuja al doble y CTk lo
    reduce segun el escalado de Windows: queda nitido al 100% y al 150%.
    None si Windows no tiene la fuente de iconos (los botones quedan solo con texto)."""
    ruta = _ruta_fuente_iconos()
    if ruta is None:
        return None
    lado = tamano * 3
    fuente = ImageFont.truetype(str(ruta), round(lado * 0.82))
    imagen = Image.new("RGBA", (lado, lado), (0, 0, 0, 0))
    dibujo = ImageDraw.Draw(imagen)
    dibujo.text((lado / 2, lado / 2), ICONOS[nombre], font=fuente, fill=color, anchor="mm")
    if nombre == "girar_izq":
        imagen = imagen.transpose(Image.Transpose.FLIP_LEFT_RIGHT)
    return ctk.CTkImage(light_image=imagen, size=(tamano, tamano))


@cache
def fuente(tipo: str) -> ctk.CTkFont:
    """Fuente de la jerarquia tipografica (ver TIPOS). Requiere la ventana creada."""
    familia, tamano, peso = TIPOS[tipo]
    return ctk.CTkFont(family=familia, size=tamano, weight=peso)


# --- Botones -----------------------------------------------------------------
# Jerarquia: primario (amarillo, la accion principal), secundario (contorno),
# terciario (solo texto/icono) y destructivo (rojo, solo para borrar).
def _estilo(tipo: str) -> dict:
    estilos = {
        "primario": {
            "fg_color": COLOR["amarillo"],
            "hover_color": COLOR["amarillo_activo"],
            "text_color": COLOR["texto"],
            "text_color_disabled": COLOR["texto_3"],
            "border_width": 0,
            "height": ALTO_BOTON,
            "font": fuente("boton"),
        },
        "secundario": {
            "fg_color": COLOR["superficie"],
            "hover_color": COLOR["hover"],
            "text_color": COLOR["texto"],
            "text_color_disabled": COLOR["texto_3"],
            "border_width": 1,
            "border_color": COLOR["borde_control"],
            "height": ALTO_BOTON,
            "font": fuente("boton"),
        },
        "terciario": {
            "fg_color": "transparent",
            "hover_color": COLOR["hover"],
            "text_color": COLOR["texto_2"],
            "text_color_disabled": COLOR["texto_3"],
            "border_width": 0,
            "height": ALTO_BOTON,
            "font": fuente("boton"),
        },
        "destructivo": {
            "fg_color": "transparent",
            "hover_color": COLOR["rojo_suave"],
            "text_color": COLOR["rojo"],
            "text_color_disabled": COLOR["texto_3"],
            "border_width": 0,
            "height": ALTO_BOTON,
            "font": fuente("boton"),
        },
    }
    return estilos[tipo] | {"corner_radius": RADIO}


def boton(padre, texto: str, comando=None, tipo: str = "secundario", icono_nombre: str | None = None,
          **opciones) -> ctk.CTkButton:
    """Boton con el estilo de la jerarquia 'tipo' y, opcionalmente, un icono a la izquierda."""
    imagen = icono(icono_nombre, 16) if icono_nombre else None
    return ctk.CTkButton(
        padre, text=texto, command=comando, image=imagen,
        **(_estilo(tipo) | {"compound": "left"} | opciones),
    )


def boton_icono(padre, icono_nombre: str, comando=None, tamano: int = LADO_BOTON_ICONO,
                **opciones) -> ctk.CTkButton:
    """Boton cuadrado solo con icono (siempre llevar tooltip: ver Tooltip)."""
    return ctk.CTkButton(
        padre, text="", command=comando, image=icono(icono_nombre, 16),
        **(_estilo("secundario") | {"width": tamano, "height": tamano} | opciones),
    )
