"""
Interfaz principal. Tres zonas: barra lateral con el flujo de trabajo (Foto,
Formato, Ajustar, Exportar), la vista previa al centro y un inspector a la
derecha que muestra solo las herramientas del paso actual. Abajo, una barra de
estado con la accion principal (Generar y exportar).

La App es la unica fuente de verdad del estado (foto, formato, encuadre, fondo,
pincel, datos, salida); los componentes visuales (src/gui/componentes.py) solo
lo muestran. Colores, fuentes e iconos salen de src/gui/tema.py.

Flujo: cargar una foto (en segundo plano: se detecta el rostro y el contorno de
la persona y se calcula el encuadre ideal) -> elegir formato -> ajustar
(encuadre, fondo, pincel, luz, datos) -> exportar: corrige la iluminacion ->
recorta -> quita el fondo -> dibuja el letrero -> guarda (foto sola, hoja con
copias o foto digital).
El fondo se quita DESPUES de recortar: sobre la foto completa de un celular tarda
~10 veces mas para un resultado practicamente igual.
"""

import os
import sys
import threading
import tkinter
import traceback
from datetime import datetime
from functools import partial
from pathlib import Path
from tkinter import colorchooser, filedialog, messagebox

import customtkinter as ctk
import numpy as np
from PIL import Image, ImageDraw
from tkinterdnd2 import DND_FILES, TkinterDnD

from src.core.fondo import (
    COLORES_FONDO,
    aplicar_pinceladas,
    color_aceptado,
    mascara_persona,
    precargar_modelos,
    quitar_fondo,
    suavizar_mechones,
)
from src.core.formatos import FormatosInvalidos, cargar_formatos_con_errores, tamano_px, variante
from src.core.iluminacion import corregir_iluminacion
from src.core.imagen import (
    FotoInvalida,
    Rostro,
    abrir_foto,
    ampliacion,
    cabeza_mm,
    caja_dentro,
    contar_rostros,
    copias_en_hoja,
    detectar_rostro,
    encuadre_automatico,
    generar_foto,
    girar,
    girar_punto,
    giro_para_enderezar,
    guardar_digital,
    guardar_para_imprimir,
    hoja_de_copias,
    medidas_cabeza,
    recortar_caja,
    validar_destino,
)
from src.core.letrero import FRACCION_MAXIMA, FRACCION_MINIMA, agregar_letrero, fraccion_banda
from src.gui.componentes import (
    Aviso,
    BarraEstado,
    BarraVista,
    Seccion,
    Sidebar,
    ZonaSoltar,
    boton_repetible,
    con_tooltip,
    fila_control,
    habilitar,
    separador,
)
from src.gui.tema import (
    ANCHO_INSPECTOR,
    COLOR,
    ESPACIO,
    RADIO,
    TAMANO_MINIMO_VENTANA,
    boton,
    boton_icono,
    fuente,
    icono,
)
from src.utils.rut import formatear_rut, limpiar_texto_rut

ctk.set_appearance_mode("light")

# --- Flujo de trabajo (pasos de la barra lateral) ----------------------------
PASOS = [
    ("foto", "Foto", "foto"),
    ("formato", "Formato", "formato"),
    ("ajustar", "Ajustar", "ajustar"),
    ("exportar", "Exportar", "exportar"),
]
TITULOS_PASO = {
    "foto": ("Foto", "La foto cargada y lo que se detectó en ella."),
    "formato": ("Formato", "El documento y su fondo: el encuadre se adapta solo."),
    "ajustar": ("Ajustar", "Encuadre, luz y datos del recuadro."),
    "exportar": ("Exportar", "Cómo guardar la foto final."),
}

# --- Vista previa --------------------------------------------------------------
MARGEN_VISTA = (56, 72)  # espacio libre alrededor de la foto en el lienzo (x, y)
TAMANO_VISTA_MINIMO = (160, 200)
# La vista previa trabaja con una copia reducida de este lado maximo (fluida al
# girar y pintar, y con detalle suficiente para una vista previa grande)
LADO_MAXIMO_COPIA_VISTA = 1600
PASO_ZOOM = 1.06  # cuanto acerca/aleja el encuadre cada paso (rueda o boton)
# Sobre esta ampliacion la foto no tiene resolucion suficiente y sale borrosa
AMPLIACION_MAXIMA = 1.25
PASO_GIRO = 0.5  # grados por clic en los botones de giro
PASO_MOVER = 0.01  # cuanto mueve cada paso de los botones de posicion (1% del encuadre)
PASO_LETRERO = 0.01  # cuanto sube/baja el recuadro de datos cada paso (1% de la foto)
MARGEN_AGARRE_LETRERO = 0.03  # cuanto por encima del recuadro ya se puede agarrar su borde
TEXTO_AYUDA_VISTA = "Arrastra para mover · rueda del mouse para zoom"
TEXTO_AYUDA_QUITAR = "Pinta lo que sobra del fondo · Ctrl+rueda: lupa"
TEXTO_AYUDA_RECUPERAR = "Pinta lo que falta de la persona · Ctrl+rueda: lupa"
# Lupa (zoom de la vista, no del encuadre). Rueda con el pincel, Ctrl+rueda o
# los botones del lienzo.
# ponytail: la lupa amplia la copia reducida de la vista; sobre 3x se ve borroso
# (para mas, habria que dibujar desde la foto completa)
PASO_LUPA, LUPA_MAXIMA = 1.25, 3.0

# --- Pincel inteligente ----------------------------------------------------------
RADIO_PINCEL_MIN, RADIO_PINCEL_MAX, RADIO_PINCEL_INICIAL = 3, 30, 10  # px de la vista
COLOR_QUITAR, COLOR_RECUPERAR = (201, 42, 34), (46, 125, 79)  # trazo rojo / verde
OPACIDAD_FONDO_QUITADO = 0.4  # al recuperar, cuanto se ve el fondo quitado

# --- Formulario -------------------------------------------------------------------
EXTENSIONES_FOTO = (".jpg", ".jpeg", ".png", ".bmp", ".heic", ".heif")
OPCION_PERSONALIZADO = "Personalizado..."
SUFIJO_ESTANDAR = " (predeterminado)"
MEDIDA_MINIMA_CM, MEDIDA_MAXIMA_CM = 1.5, 15.0  # limites del tamano personalizado
NOMBRE_COLOR = {color: nombre for nombre, color in COLORES_FONDO}
LADO_MUESTRA_COLOR = 30

# --- Exportacion -------------------------------------------------------------------
SALIDA_FOTO, SALIDA_HOJA = "Foto sola", "Imprimir"
NOMBRE_HOJA = {"10x15": "10×15 cm", "A4": "A4"}  # claves de HOJAS (src/core/imagen.py)

# --- Mensajes para el usuario (sin detalles tecnicos: esos van a errores.log) ----
MENSAJE_FOTO_INVALIDA = "No se pudo abrir la foto. Usa un archivo JPG, PNG, BMP o HEIC que no esté dañado."
MENSAJE_SIN_MODELO = (
    "No se pudo cargar el modelo para quitar el fondo. La primera vez se necesita "
    "internet para descargarlo; mientras tanto puedes encuadrar igual."
)
MENSAJE_ERROR_EXPORTAR = "No se pudo generar la foto. El detalle quedó guardado en errores.log."
MENSAJE_ERROR_GUARDAR = "No se pudo guardar el archivo. Revisa que la carpeta exista y que el archivo no esté abierto en otro programa."


class App(ctk.CTk, TkinterDnD.DnDWrapper):
    def __init__(self):
        super().__init__(fg_color=COLOR["fondo"])
        # Arrastrar y soltar archivos (Tk no lo trae; lo agrega la extension tkdnd).
        # Se registra la ventana entera: se puede soltar la foto en cualquier parte.
        self.TkdndVersion = TkinterDnD._require(self)
        self.drop_target_register(DND_FILES)
        self.dnd_bind("<<Drop>>", self._soltar_archivo)
        self.dnd_bind("<<DropEnter>>", lambda e: self._resaltar_soltar(e, True))
        self.dnd_bind("<<DropLeave>>", lambda e: self._resaltar_soltar(e, False))
        self.title("Fotos Carnet")
        self.minsize(*TAMANO_MINIMO_VENTANA)
        self.geometry("1280x800+20+10")
        self.after(0, lambda: self.state("zoomed"))  # maximizada: la foto se ve grande

        # Los formatos con errores se omiten (con aviso); si ninguno sirve,
        # FormatosInvalidos llega a iniciar() y se explica antes de cerrar
        self.formatos, errores_formatos = cargar_formatos_con_errores()
        # Foto tal como se cargo y su contorno de persona (sin girar). Cada giro
        # parte de estas, asi girar varias veces no va perdiendo nitidez.
        self.ruta_foto: Path | None = None
        self.imagen_base: Image.Image | None = None
        self.mascara_base: Image.Image | None = None
        self.centro_giro = (0.0, 0.0)  # los ojos: al girar, la cara no se mueve
        self.angulo = 0.0
        self.angulo_auto = 0.0  # el que endereza la cabeza (calculado al cargar)
        # Foto y contorno ya girados: sobre estos se encuadra y se exporta
        self.imagen_original: Image.Image | None = None
        self.mascara: Image.Image | None = None  # contorno de la persona (o None)
        self.rostro: Rostro | None = None
        self.medidas: tuple[float, float] | None = None  # (coronilla, menton) en px
        # Encuadre actual en pixeles de la foto original (ver src/core/imagen.py)
        self.caja: tuple[float, float, float, float] | None = None
        self.encuadre_incompleto = False  # sin edicion y la foto no cubre el encuadre
        # Copias reducidas SIN GIRAR para la vista previa (ver _preparar_vista) y
        # sus versiones giradas al angulo actual (ver _vista)
        self.vista_base: Image.Image | None = None
        self.vista_base_iluminada: Image.Image | None = None  # con la luz corregida
        self.vista_base_mascara: Image.Image | None = None  # silueta de la persona
        self.cara_base: tuple[float, float, float, float] | None = None
        self._giradas: dict = {}
        self.vista_escala = 1.0
        # Trazos del pincel inteligente: (quitar, puntos, radio) con quitar=True
        # (pincel Quitar) o False (Recuperar), en pixeles de la foto SIN GIRAR (asi
        # siguen en su lugar si despues se gira, mueve o hace zoom)
        self.trazos: list[tuple[bool, list[tuple[float, float]], float]] = []
        self.trazos_deshechos: list[tuple[bool, list[tuple[float, float]], float]] = []
        self.version_trazos = 0  # cambia con cada trazo (invalida la vista)
        self.modo_pincel: str | None = None  # None, "quitar" o "recuperar"
        # Trazo en curso: (quitar, puntos en la foto, puntos en la vista, radio en
        # la vista, radio en la foto)
        self._trazo_actual = None
        # Lupa: (x, y, lado) de la parte del encuadre que se ve, en fracciones del
        # encuadre; (0, 0, 1) = se ve entero
        self._lupa = (0.0, 0.0, 1.0)
        # Tamano disponible para la vista previa (px logicos): crece con la ventana
        self._tamano_vista = (420, 560)
        self._ancho_vista, self._alto_vista = 1, 1  # tamano de la foto dibujada
        self._ultimo_mouse: tuple[int, int] | None = None
        self._arrastrando_letrero = False
        # Alto del recuadro de datos elegido a mano (parte de la foto); None = automatico
        self.fraccion_letrero: float | None = None
        self._id_foto = 0  # cambia con cada foto cargada (descarta resultados viejos)
        self.rostros_detectados = 0  # caras de tamano comparable a la principal
        self.paso = "foto"  # paso del flujo que muestra el inspector
        self._ocupado = False  # analizando o exportando (no se puede exportar)
        self._exportando = False
        self.protocol("WM_DELETE_WINDOW", self._cerrar)
        self._redimension_pendiente = None
        self.ultima_exportacion: Path | None = None
        self.color_fondo = COLORES_FONDO[0][1]
        self.color_propio = COLORES_FONDO[0][1]

        self._construir_widgets()
        self._actualizar_formato_ui()
        self._aplicar_restricciones()
        self._mostrar_inicio(True)

        self.bind("<Control-z>", lambda _e: self._atajo(self._deshacer))
        self.bind("<Control-y>", lambda _e: self._atajo(self._rehacer))
        self.bind("<Control-o>", lambda _e: self.cargar_foto())
        self.bind("<Control-e>", lambda _e: self.exportar())
        # La rueda en Windows llega al widget con foco, no al que esta bajo el
        # mouse: se escucha en toda la ventana y se filtra por posicion.
        self.bind("<MouseWheel>", self._rueda)

        # Los modelos de fondo tardan unos segundos en cargar: se cargan mientras
        # el usuario elige la foto (con aviso en la barra de estado).
        self._precargar()
        if errores_formatos:
            registrar_aviso()
            self.after(1500, lambda: self.barra.mostrar_estado(
                "Se omitieron formatos con errores. Revisa config/formatos.json.", "aviso"))

    # =========================================================================
    # Construccion de la interfaz
    # =========================================================================

    def _construir_widgets(self):
        self.grid_columnconfigure(2, weight=1)
        self.grid_rowconfigure(0, weight=1)

        self.sidebar = Sidebar(self, PASOS, self._ir_a_paso)
        self.sidebar.grid(row=0, column=0, sticky="ns")
        ctk.CTkFrame(self, width=1, fg_color=COLOR["borde"], corner_radius=0).grid(
            row=0, column=1, sticky="ns"
        )
        self._construir_lienzo()
        self.separador_inspector = ctk.CTkFrame(self, width=1, fg_color=COLOR["borde"], corner_radius=0)
        self.separador_inspector.grid(row=0, column=3, sticky="ns")
        self._construir_inspector()
        self.barra = BarraEstado(self)
        self.barra.grid(row=1, column=0, columnspan=5, sticky="ew")

    def _construir_lienzo(self):
        """Zona central: la vista previa (o la pantalla inicial) sobre un fondo neutro."""
        self.lienzo = ctk.CTkFrame(self, corner_radius=0, fg_color=COLOR["lienzo"])
        self.lienzo.grid(row=0, column=2, sticky="nsew")
        self.lienzo.bind("<Configure>", self._lienzo_cambio_tamano)

        self.label_preview = ctk.CTkLabel(self.lienzo, text="", fg_color="transparent")
        self.label_preview.bind("<ButtonPress-1>", self._inicio_arrastre)
        self.label_preview.bind("<B1-Motion>", self._arrastre)
        self.label_preview.bind("<Motion>", self._cursor_vista)
        self.label_preview.bind("<ButtonRelease-1>", self._fin_arrastre)

        self.label_ayuda = ctk.CTkLabel(
            self.lienzo, text=TEXTO_AYUDA_VISTA, font=fuente("ayuda"), text_color=COLOR["texto_2"],
            fg_color="transparent",
        )
        self.barra_vista = BarraVista(
            self.lienzo,
            al_alejar=lambda: self._usar_lupa(None, acercar=False),
            al_acercar=lambda: self._usar_lupa(None, acercar=True),
            al_ajustar=self._ajustar_vista,
        )

        # Pantalla inicial
        self.inicio = ctk.CTkFrame(self.lienzo, fg_color="transparent")
        ctk.CTkLabel(self.inicio, text="Fotos Carnet", font=fuente("titulo"), text_color=COLOR["texto"]).pack(
            pady=(0, 4)
        )
        ctk.CTkLabel(
            self.inicio, text="Fotos de documento listas para imprimir o subir en línea",
            font=fuente("secundario"), text_color=COLOR["texto_2"],
        ).pack(pady=(0, 3 * ESPACIO))
        self.zona_soltar = ZonaSoltar(self.inicio, self.cargar_foto, "JPG · PNG · BMP · HEIC")
        self.zona_soltar.pack()
        ctk.CTkLabel(
            self.inicio, text="También puedes arrastrar una foto directamente a esta ventana.",
            font=fuente("ayuda"), text_color=COLOR["texto_3"],
        ).pack(pady=(2 * ESPACIO, 0))

        # Indicador de proceso sobre la vista (analizando la foto)
        self.carga = ctk.CTkFrame(
            self.lienzo, fg_color=COLOR["superficie"], corner_radius=RADIO, border_width=1,
            border_color=COLOR["borde"],
        )
        self.carga_texto = ctk.CTkLabel(self.carga, text="", font=fuente("label"), text_color=COLOR["texto"])
        self.carga_texto.pack(padx=3 * ESPACIO, pady=(2 * ESPACIO, ESPACIO))
        self.carga_barra = ctk.CTkProgressBar(
            self.carga, width=200, height=4, mode="indeterminate",
            progress_color=COLOR["amarillo_activo"], fg_color=COLOR["borde"],
        )
        self.carga_barra.pack(padx=3 * ESPACIO, pady=(0, 2 * ESPACIO))

    def _construir_inspector(self):
        """Panel derecho: titulo del paso, sus herramientas (con scroll si no
        caben) y el boton para seguir al paso siguiente."""
        self.inspector = ctk.CTkFrame(self, width=ANCHO_INSPECTOR, corner_radius=0, fg_color=COLOR["superficie"])
        self.inspector.grid(row=0, column=4, sticky="ns")
        self.inspector.grid_propagate(False)
        self.inspector.grid_columnconfigure(0, weight=1)
        self.inspector.grid_rowconfigure(1, weight=1)

        cabecera = ctk.CTkFrame(self.inspector, fg_color="transparent")
        cabecera.grid(row=0, column=0, padx=2 * ESPACIO, pady=(3 * ESPACIO, ESPACIO), sticky="ew")
        self.titulo_paso = ctk.CTkLabel(cabecera, text="", font=fuente("titulo"), text_color=COLOR["texto"],
                                        anchor="w")
        self.titulo_paso.pack(anchor="w")
        self.subtitulo_paso = ctk.CTkLabel(
            cabecera, text="", font=fuente("secundario"), text_color=COLOR["texto_2"], anchor="w",
            justify="left", wraplength=ANCHO_INSPECTOR - 4 * ESPACIO,
        )
        self.subtitulo_paso.pack(anchor="w")

        self.contenido = ctk.CTkScrollableFrame(
            self.inspector, fg_color="transparent", scrollbar_button_color=COLOR["borde"],
            scrollbar_button_hover_color=COLOR["texto_3"],
        )
        self.contenido.grid(row=1, column=0, sticky="nsew")
        self.contenido.grid_columnconfigure(0, weight=1)
        # La barra de scroll solo aparece si el paso no cabe en la ventana
        self.contenido.bind("<Configure>", self._ajustar_scroll, add="+")
        self.contenido._parent_canvas.bind("<Configure>", self._ajustar_scroll, add="+")

        self.paneles = {
            "foto": self._panel_foto(),
            "formato": self._panel_formato(),
            "ajustar": self._panel_ajustar(),
            "exportar": self._panel_exportar(),
        }

    # --- Paso 1: Foto -----------------------------------------------------------

    def _panel_foto(self) -> ctk.CTkFrame:
        panel = ctk.CTkFrame(self.contenido, fg_color="transparent")
        panel.grid_columnconfigure(0, weight=1)
        seccion = Seccion(panel, "Foto cargada", "foto")
        seccion.grid(row=0, column=0, sticky="ew")
        c = seccion.cuerpo
        self.label_archivo = ctk.CTkLabel(c, text="", font=fuente("label_fuerte"), text_color=COLOR["texto"],
                                          anchor="w", wraplength=260, justify="left")
        self.label_archivo.grid(row=0, column=0, columnspan=6, sticky="w")
        self.label_archivo_detalle = ctk.CTkLabel(c, text="", font=fuente("secundario"),
                                                  text_color=COLOR["texto_2"], anchor="w")
        self.label_archivo_detalle.grid(row=1, column=0, columnspan=6, sticky="w", pady=(0, ESPACIO))
        self.avisos_foto = ctk.CTkFrame(c, fg_color="transparent", height=1)
        self.avisos_foto.grid(row=2, column=0, columnspan=6, sticky="ew")
        self.avisos_foto.grid_columnconfigure(0, weight=1)
        botones = ctk.CTkFrame(c, fg_color="transparent")
        botones.grid(row=3, column=0, columnspan=6, sticky="ew", pady=(ESPACIO, 0))
        boton(botones, "Cambiar foto", self.cargar_foto, "secundario", "subir").pack(side="left")
        boton(botones, "Quitar", self.quitar_foto, "destructivo", "borrar", width=90).pack(side="right")
        return panel

    def _mostrar_avisos(self, contenedor: ctk.CTkFrame, avisos: list[tuple[str, str]]):
        """Reemplaza los avisos de 'contenedor' por 'avisos' [(tipo, texto)]."""
        for hijo in contenedor.winfo_children():
            hijo.destroy()
        for i, (tipo, texto) in enumerate(avisos):
            aviso = Aviso(contenedor)
            aviso.mostrar(texto, tipo)
            aviso.grid(row=i, column=0, sticky="ew", pady=(0, 6))

    # --- Paso 2: Formato ----------------------------------------------------------

    def _panel_formato(self) -> ctk.CTkFrame:
        panel = ctk.CTkFrame(self.contenido, fg_color="transparent")
        panel.grid_columnconfigure(0, weight=1)
        seccion = Seccion(panel, "Documento", "formato")
        seccion.grid(row=0, column=0, sticky="ew")
        c = seccion.cuerpo
        c.grid_columnconfigure(0, weight=1)
        c.grid_columnconfigure(1, weight=0)

        self.nombres_formatos = [datos["nombre"] for datos in self.formatos.values()]
        opciones_menu = {
            "fg_color": COLOR["campo"], "button_color": COLOR["campo"], "button_hover_color": COLOR["hover"],
            "text_color": COLOR["texto"], "dropdown_fg_color": COLOR["superficie"],
            "dropdown_hover_color": COLOR["amarillo_suave"], "dropdown_text_color": COLOR["texto"],
            "font": fuente("label"), "dropdown_font": fuente("label"), "corner_radius": RADIO, "height": 36,
        }
        self._opciones_menu = opciones_menu
        self.combo_formato = ctk.CTkOptionMenu(
            c, values=self.nombres_formatos, command=self._on_formato_cambia, dynamic_resizing=False,
            **opciones_menu,
        )
        self.combo_formato.set(self.nombres_formatos[0])
        self.combo_formato.grid(row=0, column=0, sticky="ew")

        # Opciones de los formatos flexibles (ej. foto carnet): tamano y letrero.
        # Solo se muestran si el formato las tiene (ver _actualizar_panel_tamano).
        self.panel_tamano = ctk.CTkFrame(c, fg_color="transparent")
        self.panel_tamano.grid(row=1, column=0, sticky="ew")
        self.fila_tamano = ctk.CTkFrame(self.panel_tamano, fg_color="transparent")
        ctk.CTkLabel(self.fila_tamano, text="Tamaño (cm)", font=fuente("label"),
                     text_color=COLOR["texto_2"]).pack(anchor="w")
        self.combo_tamano = ctk.CTkOptionMenu(
            self.fila_tamano, values=[""], command=lambda _v: self._on_formato_cambia(None),
            dynamic_resizing=False, **opciones_menu,
        )
        self.combo_tamano.pack(fill="x")

        self.fila_personalizado = ctk.CTkFrame(self.panel_tamano, fg_color="transparent")
        opciones_campo = {"width": 64, "height": 34, "corner_radius": RADIO, "border_color": COLOR["borde_control"],
                          "fg_color": COLOR["campo"], "font": fuente("label")}
        self.entry_ancho = ctk.CTkEntry(self.fila_personalizado, placeholder_text="ancho", **opciones_campo)
        self.entry_alto = ctk.CTkEntry(self.fila_personalizado, placeholder_text="alto", **opciones_campo)
        self.entry_ancho.pack(side="left")
        ctk.CTkLabel(self.fila_personalizado, text=" × ", font=fuente("label")).pack(side="left")
        self.entry_alto.pack(side="left")
        ctk.CTkLabel(self.fila_personalizado, text="  cm (1,5 a 15)", font=fuente("ayuda"),
                     text_color=COLOR["texto_2"]).pack(side="left")
        for entry in (self.entry_ancho, self.entry_alto):
            entry.bind("<KeyRelease>", lambda _e: self._on_tamano_personalizado())
        self._tamano_personalizado = (3.0, 4.0)  # ultimo valor valido (cm)

        self.var_datos = ctk.BooleanVar(value=True)
        self.check_datos = self._interruptor(
            self.panel_tamano, "Incluir nombre y RUT", self.var_datos, lambda: self._on_formato_cambia(None)
        )

        # Fondo y pincel: el fondo es parte de lo que exige el documento, y el
        # pincel corrige ese mismo recorte (van juntos)
        self.seccion_fondo = self._seccion_fondo(panel)
        self.seccion_fondo.grid(row=1, column=0, sticky="ew")
        self.seccion_pincel = self._seccion_pincel(panel)
        self.seccion_pincel.grid(row=2, column=0, sticky="ew")

        # Ficha del formato: lo que exige el organismo, de un vistazo
        ficha = ctk.CTkFrame(c, fg_color="transparent")
        ficha.grid(row=2, column=0, sticky="ew", pady=(ESPACIO + 4, 0))
        ficha.grid_columnconfigure(0, weight=1)
        self.ficha_medida = ctk.CTkLabel(ficha, text="", font=fuente("titulo"), text_color=COLOR["texto"],
                                         anchor="w")
        self.ficha_medida.grid(row=2, column=0, sticky="w", pady=(0, 4))
        self.ficha_requisitos = ctk.CTkFrame(ficha, fg_color="transparent", height=1)
        self.ficha_requisitos.grid(row=3, column=0, sticky="ew")
        self.ficha_requisitos.grid_columnconfigure(1, weight=1)
        self.avisos_formato = ctk.CTkFrame(ficha, fg_color="transparent", height=1)
        self.avisos_formato.grid(row=4, column=0, sticky="ew", pady=(4, 0))
        self.avisos_formato.grid_columnconfigure(0, weight=1)
        # El mismo boton que en Ajustar: tras cambiar de formato o de tamano se
        # puede volver al encuadre ideal sin ir al paso siguiente
        boton(c, "Encuadre automático", self._encuadre_y_giro_auto, "secundario", "restablecer").grid(
            row=3, column=0, sticky="ew", pady=(4, 0)
        )
        return panel

    def _interruptor(self, padre, texto: str, variable, comando) -> ctk.CTkCheckBox:
        """Casilla de opcion: marcada = amarilla con un check negro, sin marcar =
        solo el contorno (el estado se ve por el check, no solo por el color)."""
        return ctk.CTkCheckBox(
            padre, text=texto, variable=variable, command=comando, font=fuente("label"),
            text_color=COLOR["texto"], fg_color=COLOR["amarillo_activo"], hover_color=COLOR["amarillo"],
            border_color=COLOR["riel"], checkmark_color=COLOR["texto"], checkbox_width=22,
            checkbox_height=22, corner_radius=6, border_width=2,
        )

    def _actualizar_ficha(self, formato: dict):
        """Ficha del formato: medida y requisitos oficiales."""
        if "px" in formato:
            ancho_px, alto_px = tamano_px(formato)
            self.ficha_medida.configure(text=f"{ancho_px} × {alto_px} px")
        else:
            self.ficha_medida.configure(
                text=f"{self._cm(formato['ancho_mm'] / 10)} × {self._cm(formato['alto_mm'] / 10)} cm"
            )
        requisitos = []
        if "cabeza_mm" in formato:
            minimo, maximo = formato["cabeza_mm"]
            requisitos.append(("recortar", f"Cabeza de {self._cm(minimo)} a {self._cm(maximo)} mm (mentón a coronilla)"))
        if formato.get("fondos"):
            requisitos.append(("fondo", f"Fondo {self._lista_colores(formato['fondos'])}"))
        if "peso_kb" in formato:
            minimo, maximo = formato["peso_kb"]
            requisitos.append(("digital", f"Archivo JPG de {minimo:g} a {maximo:g} KB, para subir en línea"))
        elif "px" not in formato:
            requisitos.append(("imprimir", f"Impresión a {formato['dpi']} DPI"))
        if self._lineas_vista(formato):
            requisitos.append(("texto", "Lleva recuadro con nombre y RUT"))
        for hijo in self.ficha_requisitos.winfo_children():
            hijo.destroy()
        for i, (nombre_icono, texto) in enumerate(requisitos):
            ctk.CTkLabel(self.ficha_requisitos, text="", image=icono(nombre_icono, 14, COLOR["texto_2"]),
                         width=18).grid(row=i, column=0, sticky="n", pady=2)
            ctk.CTkLabel(self.ficha_requisitos, text=texto, font=fuente("secundario"), text_color=COLOR["texto"],
                         anchor="w", justify="left", wraplength=225).grid(
                row=i, column=1, sticky="w", padx=(6, 0), pady=2)
        avisos = []
        if formato.get("sin_edicion"):
            avisos.append(("aviso", "Este organismo rechaza fotos editadas: solo se puede recortar y "
                                    "ajustar el tamaño. El fondo, la luz y el giro quedan como en la foto."))
        self._mostrar_avisos(self.avisos_formato, avisos)

    # --- Paso 3: Ajustar ----------------------------------------------------------

    def _panel_ajustar(self) -> ctk.CTkFrame:
        panel = ctk.CTkFrame(self.contenido, fg_color="transparent")
        panel.grid_columnconfigure(0, weight=1)
        self.aviso_sin_edicion = Aviso(panel)
        self.aviso_sin_edicion.mostrar(
            "Formato sin edición: solo puedes mover y acercar la foto. El giro y la luz "
            "no están disponibles porque el organismo rechaza fotos retocadas.",
            "info",
        )
        self.seccion_encuadre = self._seccion_encuadre(panel)
        self.seccion_luz = self._seccion_luz(panel)
        # Datos del recuadro (solo en formatos con letrero, ver _actualizar_formato_ui)
        self.seccion_datos = self._seccion_datos(panel)
        for fila, widget in enumerate((self.aviso_sin_edicion, self.seccion_encuadre, self.seccion_luz,
                                       self.seccion_datos)):
            widget.grid(row=fila, column=0, sticky="ew",
                        **({"padx": 2 * ESPACIO, "pady": (0, 2 * ESPACIO)} if fila == 0 else {}))
        return panel

    def _seccion_encuadre(self, padre) -> Seccion:
        """Zoom, posicion y giro (los mismos ajustes que con el mouse, por si el
        mouse falla o para ajustes finos; se repiten al mantenerlos)."""
        seccion = Seccion(padre, "Encuadre", "recortar")
        c = seccion.cuerpo
        p = PASO_MOVER
        fila_control(
            c, 0, "Zoom",
            boton_repetible(c, "alejar", lambda: self._zoom(acercar=False), "Alejar (cabeza más chica)"),
            boton_repetible(c, "acercar", lambda: self._zoom(acercar=True), "Acercar (cabeza más grande)"),
        )
        fila_control(
            c, 1, "Posición",
            boton_repetible(c, "izquierda", lambda: self._mover_foto(-p, 0), "Mover la foto a la izquierda"),
            boton_repetible(c, "derecha", lambda: self._mover_foto(p, 0), "Mover la foto a la derecha"),
            boton_repetible(c, "arriba", lambda: self._mover_foto(0, -p), "Subir la foto"),
            boton_repetible(c, "abajo", lambda: self._mover_foto(0, p), "Bajar la foto"),
        )
        self.boton_giro_izq = boton_repetible(c, "girar_izq", lambda: self._girar_manual(PASO_GIRO),
                                              "Girar a la izquierda")
        self.boton_giro_der = boton_repetible(c, "girar_der", lambda: self._girar_manual(-PASO_GIRO),
                                              "Girar a la derecha")
        self.label_giro_titulo = fila_control(c, 2, "Rotación", self.boton_giro_izq, self.boton_giro_der)
        self.label_giro = ctk.CTkLabel(c, text="0,0°", font=fuente("secundario"), text_color=COLOR["texto_2"])
        self.label_giro.grid(row=2, column=1, sticky="e", padx=(0, 4))

        self.label_medida = ctk.CTkLabel(c, text="", font=fuente("secundario"), anchor="w", compound="left",
                                         justify="left", wraplength=260)
        self.label_medida.grid(row=4, column=0, columnspan=6, sticky="w", pady=(ESPACIO, 0))
        boton(c, "Encuadre automático", self._encuadre_y_giro_auto, "secundario", "restablecer").grid(
            row=5, column=0, columnspan=6, sticky="ew", pady=(ESPACIO, 0)
        )
        return seccion

    def _seccion_fondo(self, padre) -> Seccion:
        """Reemplazo del fondo: color (los mas usados en fotos de documento o
        cualquier otro con el selector de Windows) y mechones sueltos."""
        seccion = Seccion(padre, "Fondo", "fondo")
        c = seccion.cuerpo
        c.grid_columnconfigure(0, weight=1)
        c.grid_columnconfigure(1, weight=0)
        self.var_quitar_fondo = ctk.BooleanVar(value=True)
        self.check_fondo = self._interruptor(c, "Reemplazar el fondo", self.var_quitar_fondo, self._on_fondo_cambia)
        self.check_fondo.grid(row=0, column=0, sticky="w")

        self.bloque_colores = ctk.CTkFrame(c, fg_color="transparent")
        self.bloque_colores.grid(row=1, column=0, sticky="ew", pady=(ESPACIO, 0))
        fila_colores = ctk.CTkFrame(self.bloque_colores, fg_color="transparent")
        fila_colores.pack(anchor="w")
        self.botones_color: dict[str, ctk.CTkButton] = {}
        for nombre, color in COLORES_FONDO:
            muestra = self._muestra_color(fila_colores, color, lambda c=color: self._elegir_color(c))
            con_tooltip(muestra, nombre)
            muestra.pack(side="left", padx=(0, 6))
            self.botones_color[color] = muestra
        # Muestra del color elegido con "Otro...": aparece recien al elegir uno
        self.boton_color_propio = self._muestra_color(
            fila_colores, self.color_propio, lambda: self._elegir_color(self.color_propio)
        )
        self.boton_otro_color = boton_icono(fila_colores, "fondo", self._otro_color, tamano=LADO_MUESTRA_COLOR)
        con_tooltip(self.boton_otro_color, "Otro color...")
        self.boton_otro_color.pack(side="left")
        self.label_color = ctk.CTkLabel(self.bloque_colores, text="", font=fuente("secundario"),
                                        text_color=COLOR["texto_2"], anchor="w")
        self.label_color.pack(anchor="w", pady=(4, 0))
        self.aviso_fondo = Aviso(self.bloque_colores)

        self.var_mechones = ctk.BooleanVar(value=True)
        self.check_mechones = self._interruptor(c, "Suavizar pelitos y mechones sueltos", self.var_mechones,
                                                self._dibujar_vista)
        self.check_mechones.grid(row=2, column=0, sticky="w", pady=(2 * ESPACIO, 0))
        self.aviso_modelo = Aviso(c)
        self.aviso_modelo.mostrar(MENSAJE_SIN_MODELO, "aviso")
        self.aviso_modelo.grid(row=3, column=0, sticky="ew", pady=(ESPACIO, 0))
        self.aviso_modelo.grid_remove()
        self._elegir_color(self.color_fondo, redibujar=False)
        return seccion

    def _seccion_pincel(self, padre) -> Seccion:
        """Pincel inteligente: Quitar (lo que el modelo dejo como persona sin serlo,
        ej. una pantalla oscura junto al pelo) o Recuperar (lo que quito sin serlo,
        ej. un mechon). Al soltar, el borde se ajusta por color."""
        seccion = Seccion(padre, "Pincel inteligente", "pincel")
        c = seccion.cuerpo
        modos = ctk.CTkFrame(c, fg_color="transparent")
        modos.grid(row=0, column=0, columnspan=6, sticky="ew")
        modos.grid_columnconfigure((0, 1), weight=1)
        self.botones_pincel = {}
        for i, (modo, texto, nombre_icono, ayuda) in enumerate((
            ("quitar", "Quitar", "borrador", "Pinta lo que sobra del fondo (sin precisión: el borde se ajusta solo)"),
            ("recuperar", "Recuperar", "pincel",
             "Pinta lo que falta de la persona (sin precisión: el borde se ajusta solo)"),
        )):
            b = boton(modos, texto, lambda m=modo: self._alternar_pincel(m), "secundario", nombre_icono)
            b.grid(row=0, column=i, sticky="ew", padx=(0, 6) if i == 0 else 0)
            con_tooltip(b, ayuda)
            self.botones_pincel[modo] = b
        ctk.CTkLabel(c, text="Tamaño", font=fuente("label"), text_color=COLOR["texto_2"]).grid(
            row=1, column=0, sticky="w", pady=(ESPACIO, 0))
        self.slider_pincel = ctk.CTkSlider(
            c, from_=RADIO_PINCEL_MIN, to=RADIO_PINCEL_MAX, progress_color=COLOR["amarillo"],
            button_color=COLOR["amarillo_activo"], button_hover_color=COLOR["amarillo_activo"],
            fg_color=COLOR["borde"], width=150,
        )
        self.slider_pincel.set(RADIO_PINCEL_INICIAL)
        self.slider_pincel.grid(row=1, column=1, columnspan=5, sticky="e", pady=(ESPACIO, 0))
        self.boton_deshacer = con_tooltip(boton_icono(c, "deshacer", self._deshacer), "Deshacer (Ctrl+Z)")
        self.boton_rehacer = con_tooltip(boton_icono(c, "rehacer", self._rehacer), "Rehacer (Ctrl+Y)")
        fila_control(c, 2, "Trazos", self.boton_deshacer, self.boton_rehacer)
        return seccion

    def _seccion_luz(self, padre) -> Seccion:
        seccion = Seccion(padre, "Iluminación", "luz")
        c = seccion.cuerpo
        self.var_iluminacion = ctk.BooleanVar(value=True)
        self.check_iluminacion = self._interruptor(c, "Luz de estudio", self.var_iluminacion, self._dibujar_vista)
        self.check_iluminacion.grid(row=0, column=0, sticky="w")
        ctk.CTkLabel(
            c, text="Corrige la exposición y empareja el lado oscuro y el claro de la cara.",
            font=fuente("ayuda"), text_color=COLOR["texto_2"], justify="left", anchor="w", wraplength=270,
        ).grid(row=1, column=0, sticky="w", pady=(4, 0))
        return seccion

    def _seccion_datos(self, padre) -> Seccion:
        """Nombres, apellidos y RUT del recuadro. Van separados porque en el
        letrero se imprimen en lineas distintas: nombres arriba, apellidos al
        medio, RUT abajo."""
        seccion = Seccion(padre, "Datos del recuadro", "texto")
        c = seccion.cuerpo
        opciones_campo = {"height": 34, "corner_radius": RADIO, "border_color": COLOR["borde_control"],
                          "fg_color": COLOR["campo"], "font": fuente("label")}

        def campo(fila, texto, ejemplo):
            etiqueta = ctk.CTkLabel(c, text=texto, font=fuente("label"), text_color=COLOR["texto_2"], anchor="w",
                                    width=74)
            etiqueta.grid(row=fila, column=0, sticky="w", pady=3)
            entry = ctk.CTkEntry(c, placeholder_text=ejemplo, **opciones_campo)
            entry.grid(row=fila, column=1, columnspan=5, sticky="ew", pady=3)
            return etiqueta, entry

        self.label_nombres, self.entry_nombres = campo(0, "Nombres", "Ej: Juan Pedro")
        self.label_apellidos, self.entry_apellidos = campo(1, "Apellidos", "Ej: Pérez Soto")
        self.label_rut, self.entry_rut = campo(2, "RUT", "Ej: 12345678-9")
        # El letrero de la vista previa se actualiza mientras se escribe
        for entry in (self.entry_nombres, self.entry_apellidos):
            entry.bind("<KeyRelease>", lambda _e: self._datos_cambiaron())
        self.entry_rut.bind("<KeyRelease>", self._on_rut_escrito)
        self.botones_letrero = (
            boton_repetible(c, "abajo", lambda: self._mover_letrero(-PASO_LETRERO), "Recuadro más bajo"),
            boton_repetible(c, "arriba", lambda: self._mover_letrero(PASO_LETRERO), "Recuadro más alto"),
        )
        fila_control(c, 3, "Altura", *self.botones_letrero)
        self.aviso_datos = Aviso(c)
        self.aviso_datos.grid(row=4, column=0, columnspan=6, sticky="ew", pady=(ESPACIO, 0))
        self.aviso_datos.grid_remove()
        return seccion

    # --- Paso 4: Exportar ---------------------------------------------------------

    def _panel_exportar(self) -> ctk.CTkFrame:
        panel = ctk.CTkFrame(self.contenido, fg_color="transparent")
        panel.grid_columnconfigure(0, weight=1)
        seccion = Seccion(panel, "Salida", "exportar")
        seccion.grid(row=0, column=0, sticky="ew")
        c = seccion.cuerpo
        c.grid_columnconfigure(0, weight=1)
        c.grid_columnconfigure(1, weight=0)
        opciones_segmentado = {
            "selected_color": COLOR["amarillo"], "selected_hover_color": COLOR["amarillo_activo"],
            "unselected_color": COLOR["campo"], "unselected_hover_color": COLOR["hover"],
            "fg_color": COLOR["campo"], "text_color": COLOR["texto"], "font": fuente("boton"),
            "corner_radius": RADIO, "height": 34,
        }
        self.var_salida = ctk.StringVar(value=SALIDA_FOTO)
        self.selector_salida = ctk.CTkSegmentedButton(
            c, values=[SALIDA_FOTO, SALIDA_HOJA], variable=self.var_salida,
            command=lambda _v: self._actualizar_panel_exportar(), **opciones_segmentado,
        )
        self.selector_salida.grid(row=0, column=0, sticky="ew", pady=(0, ESPACIO))
        self.var_hoja = ctk.StringVar(value=NOMBRE_HOJA["10x15"])
        self.selector_hoja = ctk.CTkSegmentedButton(
            c, values=list(NOMBRE_HOJA.values()), variable=self.var_hoja,
            command=lambda _v: self._actualizar_panel_exportar(), **opciones_segmentado,
        )
        self.selector_hoja.grid(row=1, column=0, sticky="ew", pady=(0, ESPACIO))
        self.detalle_salida = ctk.CTkFrame(c, fg_color="transparent", height=1)
        self.detalle_salida.grid(row=2, column=0, sticky="ew")
        self.detalle_salida.grid_columnconfigure(1, weight=1)

        seccion_revision = Seccion(panel, "Revisión", "check")
        seccion_revision.grid(row=1, column=0, sticky="ew")
        self.avisos_exportar = seccion_revision.cuerpo
        self.avisos_exportar.grid_columnconfigure(0, weight=1)
        self.avisos_exportar.grid_columnconfigure(1, weight=0)

        self.bloque_resultado = Seccion(panel, "Última exportación", "carpeta")
        self.bloque_resultado.grid(row=2, column=0, sticky="ew")
        r = self.bloque_resultado.cuerpo
        r.grid_columnconfigure(0, weight=1)
        r.grid_columnconfigure(1, weight=0)
        self.label_resultado = ctk.CTkLabel(r, text="", font=fuente("secundario"), text_color=COLOR["texto"],
                                            anchor="w", justify="left", wraplength=270)
        self.label_resultado.grid(row=0, column=0, sticky="w")
        boton(r, "Abrir carpeta", self._abrir_carpeta_exportacion, "terciario", "carpeta").grid(
            row=1, column=0, sticky="w", pady=(4, 0))
        self.bloque_resultado.grid_remove()
        return panel

    def _hojas_disponibles(self, formato: dict) -> dict[str, int]:
        """{hoja: copias} de las hojas en que cabe mas de una copia."""
        hojas = {}
        for hoja in NOMBRE_HOJA:
            columnas, filas, _ = copias_en_hoja(formato["ancho_mm"], formato["alto_mm"], hoja)
            if columnas * filas > 1:
                hojas[hoja] = columnas * filas
        return hojas

    def _hoja_elegida(self) -> str | None:
        """Clave de la hoja elegida para imprimir ("10x15", "A4") o None si es la
        foto sola (o un formato digital)."""
        formato = self._formato_seleccionado()
        if "px" in formato or self.var_salida.get() != SALIDA_HOJA:
            return None
        hojas = self._hojas_disponibles(formato)
        elegida = next((h for h, n in NOMBRE_HOJA.items() if n == self.var_hoja.get()), None)
        return elegida if elegida in hojas else next(iter(hojas), None)

    def _actualizar_panel_exportar(self):
        """Opciones de salida segun el formato (impreso o digital) y solo los
        datos que afectan al resultado elegido."""
        formato = self._formato_seleccionado()
        ancho_px, alto_px = tamano_px(formato)
        digital = "px" in formato
        hojas = {} if digital else self._hojas_disponibles(formato)
        if digital or not hojas:
            self.selector_salida.grid_remove()
            self.var_salida.set(SALIDA_FOTO)
        else:
            self.selector_salida.grid()
        hoja = self._hoja_elegida()
        if hoja:
            self.selector_hoja.configure(values=[NOMBRE_HOJA[h] for h in hojas])
            self.var_hoja.set(NOMBRE_HOJA[hoja])
            self.selector_hoja.grid()
        else:
            self.selector_hoja.grid_remove()

        if digital:
            minimo, maximo = formato["peso_kb"]
            filas = [("Tipo", "Foto digital para trámite en línea"), ("Resolución", f"{ancho_px} × {alto_px} px"),
                     ("Peso", f"De {minimo:g} a {maximo:g} KB"), ("Archivo", "JPG · sRGB")]
        elif hoja:
            columnas, filas_hoja, _ = copias_en_hoja(formato["ancho_mm"], formato["alto_mm"], hoja)
            filas = [("Hoja", NOMBRE_HOJA[hoja]), ("Copias", f"{columnas * filas_hoja} ({columnas} × {filas_hoja})"),
                     ("Foto", f"{self._cm(formato['ancho_mm'] / 10)} × {self._cm(formato['alto_mm'] / 10)} cm"),
                     ("Corte", "Con líneas de corte"), ("Calidad", f"{formato['dpi']} DPI · sRGB · JPG"),
                     ("Imprimir", "Al 100 %, sin ajustar a la página")]
        else:
            filas = [("Tamaño", f"{self._cm(formato['ancho_mm'] / 10)} × {self._cm(formato['alto_mm'] / 10)} cm"),
                     ("Resolución", f"{ancho_px} × {alto_px} px · {formato['dpi']} DPI"),
                     ("Color", "sRGB"), ("Archivo", "JPG, calidad máxima")]
        filas.append(("Destino", "Se elige al exportar"))
        for hijo in self.detalle_salida.winfo_children():
            hijo.destroy()
        for i, (nombre, valor) in enumerate(filas):
            ctk.CTkLabel(self.detalle_salida, text=nombre, font=fuente("secundario"), text_color=COLOR["texto_2"],
                         anchor="w").grid(row=i, column=0, sticky="nw", pady=2)
            ctk.CTkLabel(self.detalle_salida, text=valor, font=fuente("secundario"), text_color=COLOR["texto"],
                         anchor="e", justify="right", wraplength=170).grid(row=i, column=1, sticky="e", pady=2)
        self._actualizar_revision()
        self._actualizar_barra_estado()

    def _actualizar_revision(self):
        """Avisos antes de exportar (antes eran ventanas emergentes)."""
        if self.imagen_base is None:
            return
        avisos = self._avisos_exportacion(self._formato_seleccionado())
        if not avisos:
            avisos = [("ok", "Todo en orden: la foto cumple lo que se puede revisar.")]
        self._mostrar_avisos(self.avisos_exportar, avisos)

    def _avisos_exportacion(self, formato: dict) -> list[tuple[str, str]]:
        """[(tipo, texto)] de lo que puede hacer que rechacen la foto."""
        avisos = []
        _, error = self._texto_letrero(formato)
        if error:
            avisos.append(("error", error))
        ancho_px, _ = tamano_px(formato)
        veces = ampliacion(self.caja, ancho_px)
        if veces > AMPLIACION_MAXIMA:
            avisos.append(("aviso", f"Poca resolución: la foto se amplía {self._cm(round(veces, 1))} veces y puede salir "
                                    "borrosa. Conviene una foto de mejor calidad o tomada más cerca."))
        fuera = self._cabeza_fuera_de_rango(formato)
        if fuera:
            avisos.append(("aviso", f"La cabeza mide {self._cm(round(fuera[0], 1))} mm y se exige entre "
                                    f"{self._cm(fuera[1])} y {self._cm(fuera[2])} mm. Ajusta el zoom o usa "
                                    "Encuadre automático."))
        if self._fondo_no_aceptado(formato):
            avisos.append(("aviso", f"Este formato pide fondo {self._lista_colores(formato['fondos'])}: "
                                    "con el color elegido la foto puede ser rechazada."))
        if self.rostro is None:
            avisos.append(("aviso", "No se detectó un rostro: revisa el encuadre a mano."))
        if self.encuadre_incompleto:
            avisos.append(("aviso", "La foto no tiene espacio suficiente alrededor de la cabeza para este "
                                    "formato: conviene tomarla desde más lejos."))
        return avisos

    # =========================================================================
    # Flujo de pasos e inspector
    # =========================================================================

    def _ir_a_paso(self, paso: str):
        if paso != "foto" and self.imagen_base is None:
            return
        if paso != "formato" and self.modo_pincel:
            # El pincel vive en Formato: al salir de ese paso se vuelve a mover la
            # foto al arrastrar (si no, se pintaria sin ver las herramientas)
            self._alternar_pincel(None)
        if paso != self.paso and self.barra.tipo in ("info", "ok") and not self.barra.progreso.winfo_ismapped():
            self.barra.mostrar_estado("")  # el mensaje del paso anterior ya no aplica
        self.paso = paso
        for clave, panel in self.paneles.items():
            if clave == paso:
                panel.grid(row=0, column=0, sticky="ew")
            else:
                panel.grid_remove()
        titulo, subtitulo = TITULOS_PASO[paso]
        self.titulo_paso.configure(text=titulo)
        self.subtitulo_paso.configure(text=subtitulo)
        self.contenido._parent_canvas.yview_moveto(0)
        if paso == "exportar":
            self._actualizar_panel_exportar()
        self._actualizar_sidebar()
        self._actualizar_barra_estado()

    def _ajustar_scroll(self, _evento=None):
        """Muestra la barra de scroll del inspector solo cuando hace falta."""
        barra = self.contenido._scrollbar
        cabe = self.contenido.winfo_reqheight() <= self.contenido._parent_canvas.winfo_height()
        if cabe and barra.winfo_ismapped():
            barra.grid_remove()
        elif not cabe and not barra.winfo_ismapped():
            barra.grid()

    def _paso_siguiente(self):
        claves = [p[0] for p in PASOS]
        i = claves.index(self.paso)
        if i + 1 < len(claves):
            self._ir_a_paso(claves[i + 1])

    def _actualizar_sidebar(self):
        claves = [p[0] for p in PASOS]
        if self.imagen_base is None:
            self.sidebar.actualizar("foto", set(), {"foto"})
            return
        i = claves.index(self.paso)
        self.sidebar.actualizar(self.paso, set(claves[:i]), set(claves))

    def _mostrar_inicio(self, si: bool):
        """Pantalla inicial (sin foto): solo la zona para soltar la foto."""
        if si:
            self.label_preview.place_forget()
            self.label_ayuda.place_forget()
            self.barra_vista.place_forget()
            self.inicio.place(relx=0.5, rely=0.5, anchor="center")
            self.inspector.grid_remove()
            self.separador_inspector.grid_remove()
            self.paso = "foto"
        else:
            self.inicio.place_forget()
            self.zona_soltar.aviso.grid_remove()
            self.label_preview.place(relx=0.5, rely=0.5, anchor="center")
            self.label_ayuda.place(x=2 * ESPACIO, y=ESPACIO + 4)
            self.barra_vista.place(relx=0.5, rely=1.0, y=-2 * ESPACIO, anchor="s")
            self.separador_inspector.grid()
            self.inspector.grid()
        self._actualizar_sidebar()
        self._actualizar_barra_estado()

    def _mostrar_carga(self, texto: str | None):
        """Indicador sobre la vista mientras se analiza la foto (None lo oculta)."""
        if texto is None:
            self.carga_barra.stop()
            self.carga.place_forget()
            return
        self.carga_texto.configure(text=texto)
        self.carga.place(relx=0.5, rely=0.5, anchor="center")
        self.carga.lift()
        self.carga_barra.start()

    def _actualizar_barra_estado(self):
        """Datos de la barra inferior y estado del boton principal."""
        if self.imagen_base is None:
            self.barra.datos()
        else:
            formato = self._formato_seleccionado()
            if "px" in formato:
                ancho_px, alto_px = tamano_px(formato)
                tecnico = f"Digital · {ancho_px}×{alto_px} px · máx. {formato['peso_kb'][1]:g} KB"
                medida = ""
            else:
                tecnico = f"{formato['dpi']} DPI · sRGB"
                medida = f" · {self._cm(formato['ancho_mm'] / 10)}×{self._cm(formato['alto_mm'] / 10)} cm"
                hoja = self._hoja_elegida()
                if hoja:
                    tecnico += f" · Hoja {NOMBRE_HOJA[hoja]}"
            self.barra.datos(
                vista=f"Vista {round(100 / self._lupa[2])} %",
                tecnico=tecnico,
                formato=self._formato_base()["nombre"] + medida,
            )
        self._actualizar_boton_principal()

    def _actualizar_boton_principal(self):
        """Un solo boton principal, abajo a la derecha: 'Continuar' hacia el paso
        siguiente y, en el ultimo paso, 'Generar y exportar'. Sin foto no se
        muestra (la pantalla inicial tiene su propio boton)."""
        b = self.barra.boton
        if self.imagen_base is None:
            b.grid_remove()
            return
        b.grid()
        claves = [p[0] for p in PASOS]
        i = claves.index(self.paso)
        if self._exportando:
            texto, nombre_icono, comando = "Generando…", "exportar", None
        elif i + 1 < len(claves):
            texto, nombre_icono, comando = f"Continuar: {PASOS[i + 1][1]}", "flecha", self._paso_siguiente
        else:
            texto, nombre_icono, comando = "Generar y exportar", "exportar", self.exportar
        activo = not self._ocupado
        b.configure(text=texto, command=comando,
                    fg_color=COLOR["amarillo"] if activo else COLOR["campo"])
        habilitar(b, activo, nombre_icono)

    # =========================================================================
    # Formato
    # =========================================================================

    def _formato_base(self) -> dict:
        """El formato tal como esta en config/formatos.json."""
        nombre = self.combo_formato.get()
        for datos in self.formatos.values():
            if datos["nombre"] == nombre:
                return datos
        raise ValueError(f"Formato no encontrado: {nombre}")

    def _formato_seleccionado(self) -> dict:
        """El formato con lo elegido en pantalla aplicado (tamano y si lleva
        letrero). Todo lo demas (encuadre, exportacion) trabaja sobre este."""
        base = self._formato_base()
        ancho = alto = None
        if "tamanos_cm" in base:
            ancho, alto = self._tamano_elegido(base)
        con_datos = not base.get("datos_opcionales") or self.var_datos.get()
        return variante(base, ancho, alto, con_datos)

    def _editable(self) -> bool:
        """False en formatos 'sin_edicion' (ej. Canada rechaza fotos editadas)."""
        return not self._formato_seleccionado().get("sin_edicion", False)

    @staticmethod
    def _cm(valor: float) -> str:
        return f"{valor:g}".replace(".", ",")  # coma decimal, como en Chile

    def _texto_tamano(self, ancho: float, alto: float) -> str:
        return f"{self._cm(ancho)} x {self._cm(alto)}"

    def _tamano_elegido(self, base: dict) -> tuple[float, float]:
        """(ancho, alto) en cm segun el selector de tamano."""
        elegido = self.combo_tamano.get()
        if elegido == OPCION_PERSONALIZADO:
            return self._tamano_personalizado
        for ancho, alto in base["tamanos_cm"]:
            texto = self._texto_tamano(ancho, alto)
            if elegido in (texto, texto + SUFIJO_ESTANDAR):
                return ancho, alto
        return tuple(base["tamanos_cm"][0])

    def _on_tamano_personalizado(self):
        """Valida lo escrito en ancho/alto (acepta coma o punto) y, si sirve,
        re-encuadra al tamano nuevo. Si no sirve, marca el campo en rojo."""
        valores = []
        for entry in (self.entry_ancho, self.entry_alto):
            try:
                valor = float(entry.get().strip().replace(",", "."))
            except ValueError:
                valor = None
            if valor is not None and not MEDIDA_MINIMA_CM <= valor <= MEDIDA_MAXIMA_CM:
                valor = None
            entry.configure(border_color=COLOR["rojo"] if valor is None else COLOR["borde_control"])
            valores.append(valor)
        if None in valores or tuple(valores) == self._tamano_personalizado:
            return
        self._tamano_personalizado = tuple(valores)
        self._on_formato_cambia(None)

    def _on_formato_cambia(self, _valor_seleccionado):
        self._actualizar_formato_ui()
        self._aplicar_restricciones()
        # Cambian la proporcion, el alto del letrero y quiza si se puede girar:
        # hay que re-encuadrar
        self._encuadre_y_giro_auto()

    def _aplicar_restricciones(self):
        """Formatos 'sin_edicion' (ej. Canada rechaza fotos editadas): solo se
        permite recortar y redimensionar. Las herramientas que no aplican se
        ocultan (con una explicacion), no quedan deshabilitadas sin contexto."""
        editable = self._editable()
        self.var_iluminacion.set(editable)
        self.var_quitar_fondo.set(editable)
        for seccion in (self.seccion_fondo, self.seccion_luz):
            if editable:
                seccion.grid()
            else:
                seccion.grid_remove()
        if editable:
            self.aviso_sin_edicion.grid_remove()
        else:
            self.aviso_sin_edicion.grid()
        for widget in (self.boton_giro_izq, self.boton_giro_der, self.label_giro, self.label_giro_titulo):
            if editable:
                widget.grid()
            else:
                widget.grid_remove()
        self._actualizar_aviso_fondo()
        self._actualizar_controles_fondo()

    def _actualizar_panel_tamano(self):
        """Muestra el selector de tamano / letrero opcional si el formato los tiene,
        cargando en el selector los tamanos de ese formato."""
        base = self._formato_base()
        # Se sacan todas las filas y se vuelven a poner solo las que van, en orden
        for fila in (self.fila_tamano, self.fila_personalizado, self.check_datos):
            fila.pack_forget()
        if "tamanos_cm" not in base and not base.get("datos_opcionales"):
            self.panel_tamano.grid_remove()
            return
        self.panel_tamano.grid()

        if "tamanos_cm" in base:
            opciones = [self._texto_tamano(a, b) for a, b in base["tamanos_cm"]]
            opciones[0] += SUFIJO_ESTANDAR
            if base.get("tamano_personalizado"):
                opciones.append(OPCION_PERSONALIZADO)
            if list(self.combo_tamano.cget("values")) != opciones:
                self.combo_tamano.configure(values=opciones)
                self.combo_tamano.set(opciones[0])
            self.fila_tamano.pack(fill="x", pady=(ESPACIO, 0))

            if self.combo_tamano.get() == OPCION_PERSONALIZADO:
                if not self.entry_ancho.get() and not self.entry_alto.get():
                    self.entry_ancho.insert(0, self._cm(self._tamano_personalizado[0]))
                    self.entry_alto.insert(0, self._cm(self._tamano_personalizado[1]))
                self.fila_personalizado.pack(fill="x", pady=(6, 0))

        if base.get("datos_opcionales"):
            self.check_datos.pack(anchor="w", pady=(ESPACIO + 4, 0))

    def _actualizar_formato_ui(self):
        """Todo lo que depende del formato: tamano, ficha, datos del recuadro y salida."""
        self._actualizar_panel_tamano()
        formato = self._formato_seleccionado()
        self._actualizar_ficha(formato)
        # Los datos del recuadro solo si el formato lleva letrero
        if self._lineas_vista(formato):
            self.seccion_datos.grid()
            for widgets, mostrar in (
                ((self.label_nombres, self.entry_nombres, self.label_apellidos, self.entry_apellidos),
                 formato.get("requiere_nombre", False)),
                ((self.label_rut, self.entry_rut), formato.get("requiere_rut", False)),
            ):
                for widget in widgets:
                    if mostrar:
                        widget.grid()
                    else:
                        widget.grid_remove()
        else:
            self.seccion_datos.grid_remove()
        self._actualizar_panel_exportar()

    # =========================================================================
    # Fondo
    # =========================================================================

    def _muestra_color(self, padre, color: str, comando) -> ctk.CTkButton:
        """Boton cuadrado pintado de 'color' (sin texto)."""
        return ctk.CTkButton(
            padre, text="", width=LADO_MUESTRA_COLOR, height=LADO_MUESTRA_COLOR, corner_radius=RADIO,
            fg_color=color, hover_color=color, border_width=1, border_color=COLOR["borde"], command=comando,
        )

    def _elegir_color(self, color: str, redibujar: bool = True):
        """Usa 'color' ("#RRGGBB") como fondo: lo marca en las muestras (borde
        grueso + nombre debajo, no solo color) y actualiza la vista previa."""
        self.color_fondo = color
        propio = color not in self.botones_color
        for muestra in (*self.botones_color.values(), self.boton_color_propio):
            muestra.configure(border_width=1, border_color=COLOR["borde"])
        elegida = self.boton_color_propio if propio else self.botones_color[color]
        elegida.configure(border_width=3, border_color=COLOR["texto"])
        self.label_color.configure(text=f"Otro color ({color})" if propio else NOMBRE_COLOR[color])
        if self._editable():
            self.var_quitar_fondo.set(True)  # elegir un color = querer ese fondo
        if redibujar:
            self._on_fondo_cambia()

    def _on_fondo_cambia(self):
        self._actualizar_aviso_fondo()
        self._actualizar_controles_fondo()
        self._dibujar_vista()

    def _actualizar_controles_fondo(self):
        """Colores, mechones y pincel solo tienen sentido al reemplazar el fondo:
        si no, se ocultan."""
        reemplaza = self.var_quitar_fondo.get() and self._editable()
        for widget in (self.bloque_colores, self.check_mechones):
            if reemplaza:
                widget.grid()
            else:
                widget.grid_remove()
        if reemplaza and self.imagen_base is not None and self.mascara_base is None:
            self.aviso_modelo.grid()
        else:
            self.aviso_modelo.grid_remove()
        self._actualizar_botones_pincel()

    @staticmethod
    def _lista_colores(nombres: list[str]) -> str:
        """["Blanco", "Gris claro", "Celeste"] -> "blanco, gris claro o celeste"."""
        nombres = [n.lower() for n in nombres]
        return nombres[0] if len(nombres) == 1 else ", ".join(nombres[:-1]) + " o " + nombres[-1]

    def _fondo_no_aceptado(self, formato: dict) -> bool:
        """El fondo se reemplaza por un color que el formato no acepta. (Si no se
        reemplaza no hay como saberlo: queda el fondo original de la foto.)"""
        return self.var_quitar_fondo.get() and not color_aceptado(self.color_fondo, formato.get("fondos"))

    def _actualizar_aviso_fondo(self):
        formato = self._formato_seleccionado()
        if self._fondo_no_aceptado(formato):
            self.aviso_fondo.mostrar(f"Este formato pide fondo {self._lista_colores(formato['fondos'])}.", "aviso")
            self.aviso_fondo.pack(fill="x", pady=(ESPACIO, 0))
        else:
            self.aviso_fondo.pack_forget()

    def _otro_color(self):
        """Selector de colores de Windows: colores basicos y paleta completa."""
        _rgb, color = colorchooser.askcolor(color=self.color_fondo, title="Elegir color de fondo", parent=self)
        if not color:
            return  # cancelado
        color = color.upper()
        if color not in self.botones_color:
            self.color_propio = color
            self.boton_color_propio.configure(fg_color=color, hover_color=color)
            self.boton_color_propio.pack(side="left", padx=(0, 6), before=self.boton_otro_color)
            con_tooltip(self.boton_color_propio, "Color elegido")
        self._elegir_color(color)

    # =========================================================================
    # Carga de la foto
    # =========================================================================

    def _resaltar_soltar(self, evento, si: bool):
        self.zona_soltar.resaltar(si)
        return evento.action

    def _soltar_archivo(self, evento):
        """Foto soltada sobre la ventana. Si se sueltan varios archivos se usa la
        primera foto; las rutas con espacios llegan entre llaves ({...})."""
        self.zona_soltar.resaltar(False)
        rutas = self.tk.splitlist(evento.data)
        fotos = [r for r in rutas if r.lower().endswith(EXTENSIONES_FOTO)]
        if not fotos:
            self._error_foto("Ese archivo no es una foto compatible. Suelta un JPG, PNG, BMP o HEIC.")
            return evento.action
        self.cargar_foto(fotos[0])
        return evento.action

    def _error_foto(self, texto: str):
        """Error al abrir una foto: junto a la zona de carga (o en el paso Foto
        si ya hay una foto cargada)."""
        if self.imagen_base is None:
            self.zona_soltar.aviso.mostrar(texto, "error")
            self.zona_soltar.aviso.grid()
        else:
            self._ir_a_paso("foto")
            self._mostrar_avisos(self.avisos_foto, [("error", texto)] + self._avisos_foto())
        self.barra.mostrar_estado(texto, "error")

    def cargar_foto(self, ruta: str | None = None):
        if self._ocupado:
            return
        if ruta is None:
            ruta = filedialog.askopenfilename(
                title="Elegir foto", filetypes=[("Imágenes", " ".join("*" + e for e in EXTENSIONES_FOTO))]
            )
        if not ruta:
            return
        self._id_foto += 1  # invalida la silueta precisa que se este calculando para otra foto
        id_foto = self._id_foto
        self._ocupado = True
        self._actualizar_barra_estado()
        self._mostrar_carga("Analizando la foto…")
        self.barra.mostrar_estado("Detectando el rostro y el contorno…", ocupado=True)

        # El analisis (abrir, detectar, silueta) corre en otro hilo para que la
        # ventana no se congele; el hilo no toca la interfaz.
        salida = {}

        def trabajo():
            try:
                salida["imagen"] = imagen = abrir_foto(ruta)
            except Exception as error:
                salida["error_abrir"] = error
                return
            try:
                salida["rostro"] = detectar_rostro(imagen)
                salida["rostros"] = contar_rostros(imagen)
            except Exception as error:
                salida["error_rostro"] = error
                salida["rostro"], salida["rostros"] = None, 0
            try:
                salida["mascara"] = mascara_persona(imagen)
            except Exception as error:
                # Sin rembg (ej. sin internet la primera vez) igual se puede encuadrar,
                # estimando la altura del pelo desde el rostro.
                salida["mascara"] = None
                salida["error_modelo"] = error

        hilo = threading.Thread(target=trabajo, daemon=True)
        hilo.start()

        def esperar():
            if hilo.is_alive():
                self.after(80, esperar)
                return
            self._ocupado = False
            self._mostrar_carga(None)
            if id_foto == self._id_foto:
                self._foto_analizada(Path(ruta), salida)
            self._actualizar_barra_estado()

        esperar()

    def _foto_analizada(self, ruta: Path, salida: dict):
        for clave in ("error_abrir", "error_rostro", "error_modelo"):
            if clave in salida and not isinstance(salida[clave], FotoInvalida):
                registrar_excepcion(salida[clave])
        if "error_abrir" in salida:
            error = salida["error_abrir"]
            self._error_foto(str(error) if isinstance(error, FotoInvalida) else MENSAJE_FOTO_INVALIDA)
            return
        imagen, rostro = salida["imagen"], salida["rostro"]
        self.ruta_foto = ruta
        self.rostros_detectados = salida["rostros"]
        self.trazos, self.trazos_deshechos, self._trazo_actual = [], [], None
        self.version_trazos += 1
        self._lupa = (0.0, 0.0, 1.0)
        self.imagen_base = imagen
        self.mascara_base = salida["mascara"]
        if rostro is not None:
            self.centro_giro = (rostro.ojos_x, rostro.ojos_y)
        else:
            self.centro_giro = (imagen.width / 2, imagen.height / 2)
        # Si la cabeza esta ladeada, la foto se endereza sola
        self.angulo_auto = giro_para_enderezar(rostro)
        # Caja de la cara en la foto sin girar (para la luz y los mechones de la vista)
        self.cara_base = (rostro.x, rostro.y, rostro.ancho, rostro.alto) if rostro is not None else None
        self._preparar_vista()
        self._mostrar_inicio(False)
        self._encuadre_y_giro_auto()

        tamano_mb = ruta.stat().st_size / 1e6 if ruta.exists() else 0
        self.label_archivo.configure(text=ruta.name)
        self.label_archivo_detalle.configure(
            text=f"{imagen.width} × {imagen.height} px · {self._cm(round(tamano_mb, 1))} MB"
        )
        self._mostrar_avisos(self.avisos_foto, self._avisos_foto())
        self._actualizar_controles_fondo()
        if self.rostro is None:
            self.barra.mostrar_estado("No se detectó un rostro: encuadra la foto a mano.", "aviso")
        else:
            self.barra.mostrar_estado("Foto lista. Elige el formato.", "ok")
        self._ir_a_paso("formato")

        if self.mascara_base is not None:
            self._mejorar_mascara(imagen)

    def _avisos_foto(self) -> list[tuple[str, str]]:
        """Lo detectado en la foto, para el paso Foto."""
        avisos = []
        if self.cara_base is None:
            avisos.append(("aviso", "No se detectó un rostro. Puedes encuadrar a mano, pero conviene una foto "
                                    "de frente, con buena luz y la cara despejada."))
        else:
            if self.rostros_detectados > 1:
                avisos.append(("aviso", f"Hay {self.rostros_detectados} caras en la foto: se usó la más grande. "
                                        "Para un documento debe aparecer una sola persona."))
            if self.angulo_auto and not self.angulo:
                avisos.append(("aviso", f"La cabeza está ladeada {self._cm(round(abs(self.angulo_auto), 1))}° y "
                                        "este formato no permite enderezarla: conviene repetir la foto."))
            elif self.angulo_auto:
                avisos.append(("ok", f"Rostro detectado. Foto enderezada "
                                     f"{self._cm(round(abs(self.angulo_auto), 1))}°."))
            else:
                avisos.append(("ok", "Rostro detectado y encuadrado automáticamente."))
        if self.encuadre_incompleto:
            avisos.append(("aviso", "La foto no tiene espacio suficiente alrededor de la cabeza para este "
                                    "formato: conviene tomarla desde más lejos."))
        return avisos

    def quitar_foto(self):
        """Deja la app sin foto, como recien abierta (se conservan el formato,
        el tamano y los datos escritos, por si se usan con la siguiente foto)."""
        self._id_foto += 1  # descarta la silueta precisa que se este calculando
        self.ruta_foto = None
        self.imagen_base = self.mascara_base = None
        self.imagen_original = self.mascara = self.rostro = self.medidas = None
        self.vista_base = self.vista_base_iluminada = None
        self.vista_base_mascara = self.cara_base = None
        self._giradas = {}
        self.caja = None
        if self.modo_pincel:
            self._alternar_pincel(None)
        self._borrar_trazos()  # despues de dejar la vista sin foto (no hay que redibujar)
        self.label_preview.configure(image=None, text="")
        # CTkLabel no suelta la imagen en su etiqueta interna de Tk: si no se
        # limpia a mano, la siguiente foto falla con "image pyimageN doesn't exist"
        self.label_preview._label.configure(image="")
        self.label_preview.image = None
        self._mostrar_inicio(True)
        self.barra.mostrar_estado("Foto quitada. Elige o arrastra otra.")

    def _mejorar_mascara(self, imagen: Image.Image):
        """
        La vista previa parte con la silueta rapida (deja restos de fondo en el
        pelo). En segundo plano se calcula la precisa, con el mismo modelo que al
        exportar, y se cambia apenas esta lista, sin tocar el encuadre ni el zoom.
        """
        id_foto = self._id_foto
        salida = {}

        def trabajo():
            try:
                salida["mascara"] = mascara_persona(imagen, precisa=True)
            except Exception as error:
                salida["error"] = error  # se queda la silueta rapida

        hilo = threading.Thread(target=trabajo, daemon=True)
        hilo.start()
        texto = "Mejorando los bordes del recorte…"
        previo = (self.barra.estado.cget("text"), self.barra.tipo)
        self.barra.mostrar_estado(texto, ocupado=True)

        def esperar():
            if hilo.is_alive():
                self.after(200, esperar)
                return
            if self.barra.estado.cget("text") == texto:  # nadie mas cambio el estado
                self.barra.mostrar_estado(*previo)
            if id_foto != self._id_foto:
                return  # mientras tanto se cargo otra foto: este resultado ya no sirve
            if "error" in salida:
                registrar_excepcion(salida["error"])
            if "mascara" in salida:
                self.mascara_base = salida["mascara"]
                self._preparar_vista()  # rehace las copias de la vista con la silueta nueva
                self._girar_vista()
                self._dibujar_vista()

        esperar()

    def _precargar(self):
        """Carga los modelos de fondo en segundo plano, con aviso en la barra."""
        salida = {}

        def trabajo():
            try:
                precargar_modelos()
            except Exception as error:
                salida["error"] = error

        hilo = threading.Thread(target=trabajo, daemon=True)
        hilo.start()
        texto = "Preparando el modelo de fondo…"
        self.barra.mostrar_estado(texto, ocupado=True)

        def esperar():
            if hilo.is_alive():
                self.after(300, esperar)
                return
            if "error" in salida:
                registrar_excepcion(salida["error"])
            if self.barra.estado.cget("text") != texto:
                return  # mientras tanto otro proceso cambio el estado
            if "error" in salida:
                self.barra.mostrar_estado("El modelo de fondo se descargará al usarlo (requiere internet).", "aviso")
            else:
                self.barra.mostrar_estado("Listo")

        esperar()

    # =========================================================================
    # Vista previa
    # =========================================================================

    def _preparar_vista(self):
        """
        Copias reducidas SIN GIRAR para la vista previa: la foto y su silueta (la
        iluminacion corregida se calcula recien cuando se pide). Se hace una vez
        por foto (o al llegar la silueta precisa): asi cada clic de giro solo gira
        copias chicas en vez de reducir la foto completa y recalcular todo.
        """
        vista = self.imagen_base.copy()
        vista.thumbnail((LADO_MAXIMO_COPIA_VISTA, LADO_MAXIMO_COPIA_VISTA))
        self.vista_escala = vista.width / self.imagen_base.width
        self.vista_base = vista
        self.vista_base_iluminada = None
        self.vista_base_mascara = None
        if self.mascara_base is not None:
            self.vista_base_mascara = self.mascara_base.resize(vista.size, Image.Resampling.BILINEAR)
        self._giradas = {}

    def _vista(self, clave: str) -> Image.Image | None:
        """Copia reducida girada segun self.angulo: 'foto', 'iluminada' o
        'mascara' (se gira la primera vez que se pide en cada angulo)."""
        if clave not in self._giradas:
            if clave == "iluminada" and self.vista_base_iluminada is None:
                cara = tuple(v * self.vista_escala for v in self.cara_base)
                self.vista_base_iluminada = corregir_iluminacion(self.vista_base, cara, self.vista_base_mascara)
            fuente_vista = {
                "foto": self.vista_base,
                "iluminada": self.vista_base_iluminada,
                "mascara": self.vista_base_mascara,
            }[clave]
            centro = (self.centro_giro[0] * self.vista_escala, self.centro_giro[1] * self.vista_escala)
            relleno = "white" if clave in ("foto", "iluminada") else 0
            self._giradas[clave] = (
                None if fuente_vista is None else girar(fuente_vista, self.angulo, centro, relleno, rapido=True)
            )
        return self._giradas[clave]

    def _silueta_vista(self) -> Image.Image | None:
        """Silueta de la persona para la vista previa (girada), con lo pintado con
        el pincel y con los mechones sueltos suavizados si esta marcado."""
        if self.vista_base_mascara is None:
            return None
        mechones = self.var_mechones.get() and self.cara_base is not None
        clave = ("silueta", mechones, self.version_trazos)
        if clave not in self._giradas:
            mascara = self._vista("mascara")
            if not self.trazos and not mechones:
                self._giradas[clave] = mascara
                return mascara
            alfa = np.asarray(mascara, dtype=np.float64) / 255
            k = self.vista_escala
            if self.trazos:
                def a_vista(x, y):
                    gx, gy = girar_punto(x, y, self.angulo, self.centro_giro)
                    return gx * k, gy * k

                pinceladas = self._pinceladas(mascara.size, a_vista, k)
                rgb = np.asarray(self._vista("foto"), dtype=np.float64) / 255
                alfa = aplicar_pinceladas(alfa, rgb, pinceladas)
            if mechones:
                # Se gira alrededor de los ojos: en la vista girada siguen en su lugar
                alfa = suavizar_mechones(alfa, self.centro_giro[1] * k, self.cara_base[2] * k)
            self._giradas[clave] = Image.fromarray((np.clip(alfa, 0, 1) * 255).round().astype(np.uint8))
        return self._giradas[clave]

    def _lienzo_cambio_tamano(self, _evento=None):
        """La vista previa crece con la ventana (se redibuja una vez que el
        tamano deja de cambiar, no en cada pixel del arrastre)."""
        if self._redimension_pendiente:
            self.after_cancel(self._redimension_pendiente)
        self._redimension_pendiente = self.after(60, self._redimensionar_vista)

    def _redimensionar_vista(self):
        self._redimension_pendiente = None
        escala = ctk.ScalingTracker.get_widget_scaling(self)
        ancho = self.lienzo.winfo_width() / escala - 2 * MARGEN_VISTA[0]
        alto = self.lienzo.winfo_height() / escala - 2 * MARGEN_VISTA[1]
        nuevo = (max(TAMANO_VISTA_MINIMO[0], ancho), max(TAMANO_VISTA_MINIMO[1], alto))
        if nuevo != self._tamano_vista:
            self._tamano_vista = nuevo
            self._dibujar_vista()

    def _imagen_vista(self) -> Image.Image:
        """Copia reducida de la foto para la vista previa, con la iluminacion
        corregida si esta marcado."""
        if self.var_iluminacion.get() and self.cara_base is not None:
            return self._vista("iluminada")
        return self._vista("foto")

    def _caja_vista(self) -> tuple[float, float, float, float]:
        """La parte del encuadre que se ve en la vista previa (todo, salvo con la lupa)."""
        x, y, lado = self._lupa
        izq, arriba, der, abajo = self.caja
        ancho, alto = der - izq, abajo - arriba
        return (izq + x * ancho, arriba + y * alto, izq + (x + lado) * ancho, arriba + (y + lado) * alto)

    def _dibujar_vista(self):
        if self.caja is None:
            return
        formato = self._formato_seleccionado()
        ancho_px, alto_px = tamano_px(formato)
        k = min(self._tamano_vista[0] / ancho_px, self._tamano_vista[1] / alto_px)
        ancho, alto = round(ancho_px * k), round(alto_px * k)
        self._ancho_vista, self._alto_vista = ancho, alto
        # Se dibuja a la resolucion real de la pantalla (escalado de Windows), asi
        # la foto se ve nitida al 125% / 150%
        s = ctk.ScalingTracker.get_widget_scaling(self)
        ancho_real, alto_real = round(ancho * s), round(alto * s)

        caja = tuple(v * self.vista_escala for v in self._caja_vista())
        vista = recortar_caja(self._imagen_vista(), caja, ancho_real, alto_real, rapido=True)
        if self.var_quitar_fondo.get() and self.vista_base_mascara is not None:
            silueta = self._silueta_vista()
            mascara = recortar_caja(silueta, caja, ancho_real, alto_real, relleno=0, rapido=True)
            fondo = Image.new("RGB", vista.size, self.color_fondo)
            if self.modo_pincel == "recuperar":
                # El fondo quitado se ve tenue: asi se ve que se puede recuperar
                fondo = Image.blend(fondo, vista, OPACIDAD_FONDO_QUITADO)
            vista = Image.composite(vista, fondo, mascara)
        if self._trazo_actual is not None:
            # Trazo en curso: rojo (quitar) o verde (recuperar) hasta soltar el mouse
            quitar, _, puntos, radio, _ = self._trazo_actual
            zona = self._pintar_trazos(vista.size, [(puntos, radio)], lambda x, y: (x * s, y * s), s)
            capa = Image.fromarray((zona * 255).astype(np.uint8))
            color = COLOR_QUITAR if quitar else COLOR_RECUPERAR
            pintada = Image.blend(vista, Image.new("RGB", vista.size, color), 0.55)
            vista = Image.composite(pintada, vista, capa)
        if self._lupa[2] == 1:  # con la lupa el letrero taparia lo que se pinta
            lineas = self._lineas_vista(formato)
            vista = agregar_letrero(vista, lineas, self._fraccion_letrero(len(lineas)))

        imagen_ctk = ctk.CTkImage(light_image=vista, size=(ancho, alto))
        self.label_preview.configure(image=imagen_ctk, text="", width=ancho, height=alto)
        self.label_preview.image = imagen_ctk  # evita que el garbage collector la borre
        self._mostrar_medida(formato)
        self.label_giro.configure(text=f"{self.angulo:+.1f}°".replace(".", ","))
        self.barra_vista.porcentaje.configure(text=f"{round(100 / self._lupa[2])} %")
        self._actualizar_barra_estado()
        if self.paso == "exportar":
            self._actualizar_revision()

    def _cabeza_fuera_de_rango(self, formato: dict) -> tuple[float, float, float] | None:
        """(medida, minimo, maximo) en mm si el formato exige un alto de cabeza y
        el encuadre actual no lo cumple; None si cumple o no hay como medir."""
        if "cabeza_mm" not in formato or self.medidas is None:
            return None
        minimo, maximo = formato["cabeza_mm"]
        medida = cabeza_mm(self.medidas, self.caja, formato)
        return None if minimo <= medida <= maximo else (medida, minimo, maximo)

    def _mostrar_medida(self, formato: dict):
        """Alto de la cabeza en mm (solo formatos con requisito 'cabeza_mm'). El
        resultado se dice con icono y texto, no solo con color."""
        if "cabeza_mm" not in formato or self.medidas is None:
            self.label_medida.grid_remove()  # vacia no ocupa espacio
            return
        self.label_medida.grid()
        minimo, maximo = formato["cabeza_mm"]
        medida = cabeza_mm(self.medidas, self.caja, formato)
        cumple = self._cabeza_fuera_de_rango(formato) is None
        color = COLOR["verde"] if cumple else COLOR["rojo"]
        self.label_medida.configure(
            text=f"  Cabeza {self._cm(round(medida, 1))} mm · "
                 + ("dentro de la norma" if cumple else "fuera de la norma")
                 + f" ({self._cm(minimo)}–{self._cm(maximo)} mm)",
            image=icono("check" if cumple else "error", 14, color),
            text_color=color,
        )

    def _fraccion_letrero(self, n_lineas: int) -> float:
        """Alto del recuadro de datos (parte de la foto): el elegido a mano o, si
        no se ha movido, el que corresponde a la cantidad de lineas."""
        if n_lineas == 0:
            return 0.0
        return self.fraccion_letrero or fraccion_banda(n_lineas)

    def _lineas_vista(self, formato: dict) -> list[str]:
        """Lineas del letrero para la vista previa: lo escrito, o un ejemplo si
        el campo esta vacio (asi se ve desde el inicio cuanto tapa el letrero)."""
        lineas = []
        if formato.get("requiere_nombre", False):
            lineas.append(self.entry_nombres.get().strip().upper() or "NOMBRES")
            lineas.append(self.entry_apellidos.get().strip().upper() or "APELLIDOS")
        if formato.get("requiere_rut", False):
            rut = self.entry_rut.get().strip()
            lineas.append(formatear_rut(rut) if rut else "12.345.678-9")
        return lineas

    def _datos_cambiaron(self):
        if self.aviso_datos.winfo_ismapped():
            self.aviso_datos.grid_remove()
            self.barra.mostrar_estado("")
        self._dibujar_vista()

    def _on_rut_escrito(self, _evento=None):
        """Mientras se escribe (o pega) el RUT, descarta lo que no corresponde:
        numeros antes del guion y un numero o K despues (ver limpiar_texto_rut)."""
        texto = self.entry_rut.get()
        limpio = limpiar_texto_rut(texto)
        if limpio != texto:
            self.entry_rut.delete(0, "end")
            self.entry_rut.insert(0, limpio)
        self._datos_cambiaron()

    # --- Lupa (zoom de la vista) -------------------------------------------------

    def _uv_en_vista(self, evento) -> tuple[float, float]:
        """Posicion del mouse en la foto de la vista previa, de 0 a 1 en cada eje
        (la imagen va centrada dentro del widget). Usa la posicion en pantalla:
        sirve tambien para la rueda, que llega por la ventana."""
        escala_pantalla = ctk.ScalingTracker.get_widget_scaling(self)
        ancho, alto = self._ancho_vista * escala_pantalla, self._alto_vista * escala_pantalla
        widget = self.label_preview
        x = evento.x_root - widget.winfo_rootx()
        y = evento.y_root - widget.winfo_rooty()
        return (x - (widget.winfo_width() - ancho) / 2) / ancho, (y - (widget.winfo_height() - alto) / 2) / alto

    def _usar_lupa(self, evento, acercar: bool):
        """Acerca o aleja la vista hacia el mouse (o hacia el centro, con los
        botones): el punto bajo el mouse queda donde esta. Solo cambia lo que se
        ve, no el encuadre."""
        if self.caja is None:
            return
        u, v = (0.5, 0.5) if evento is None else (min(max(c, 0.0), 1.0) for c in self._uv_en_vista(evento))
        x, y, lado = self._lupa
        nuevo = min(1.0, max(1 / LUPA_MAXIMA, lado / PASO_LUPA if acercar else lado * PASO_LUPA))
        px, py = x + u * lado, y + v * lado  # punto bajo el mouse (fraccion del encuadre)
        x = min(max(px - u * nuevo, 0.0), 1 - nuevo)
        y = min(max(py - v * nuevo, 0.0), 1 - nuevo)
        self._lupa = (x, y, nuevo) if nuevo < 0.999 else (0.0, 0.0, 1.0)
        self._dibujar_vista()

    def _ajustar_vista(self):
        """Vuelve a ver el encuadre entero (100 %)."""
        self._lupa = (0.0, 0.0, 1.0)
        self._dibujar_vista()

    # =========================================================================
    # Pincel inteligente
    # =========================================================================

    def _pinceladas(self, tamano, transformar, escala_radio: float) -> list[tuple[bool, np.ndarray]]:
        """Los trazos como (quitar, zonas) listos para aplicar en orden. Los trazos
        seguidos del mismo tipo van juntos (un solo ajuste por color: mas rapido)."""
        grupos: list[tuple[bool, list]] = []
        for quitar, puntos, radio in self.trazos:
            if grupos and grupos[-1][0] == quitar:
                grupos[-1][1].append((puntos, radio))
            else:
                grupos.append((quitar, [(puntos, radio)]))
        return [(q, self._pintar_trazos(tamano, ts, transformar, escala_radio)) for q, ts in grupos]

    @staticmethod
    def _pintar_trazos(tamano, trazos, transformar, escala_radio: float) -> np.ndarray:
        """Dibuja 'trazos' ((puntos, radio)) en un lienzo de 'tamano' (0 a 1).
        'transformar' lleva cada punto a las coordenadas del lienzo y
        'escala_radio' el radio."""
        lienzo = Image.new("L", tamano, 0)
        dibujo = ImageDraw.Draw(lienzo)
        for puntos, radio in trazos:
            r = radio * escala_radio
            destino = [transformar(x, y) for x, y in puntos]
            if len(destino) > 1:
                dibujo.line(destino, fill=255, width=max(1, round(2 * r)), joint="curve")
            for x, y in destino:
                dibujo.ellipse([x - r, y - r, x + r, y + r], fill=255)
        return np.asarray(lienzo, dtype=np.float64) / 255

    def _evento_en_foto(self, evento):
        """(punto en la foto SIN GIRAR, punto en la vista previa) donde esta el
        mouse, o None si esta fuera de la foto."""
        u, v = self._uv_en_vista(evento)
        if not (0 <= u <= 1 and 0 <= v <= 1):
            return None
        c = self._caja_vista()
        x, y = c[0] + u * (c[2] - c[0]), c[1] + v * (c[3] - c[1])
        en_foto = girar_punto(x, y, self.angulo, self.centro_giro, inverso=True)
        return en_foto, (u * self._ancho_vista, v * self._alto_vista)

    def _alternar_pincel(self, modo: str | None):
        """Activa el pincel 'modo' ("quitar" o "recuperar"); si ya estaba activo,
        o con None, vuelve a mover la foto al arrastrar."""
        self.modo_pincel = None if modo in (None, self.modo_pincel) else modo
        for nombre, b in self.botones_pincel.items():
            activo = nombre == self.modo_pincel
            b.configure(
                fg_color=COLOR["amarillo_suave"] if activo else COLOR["superficie"],
                border_color=COLOR["amarillo_activo"] if activo else COLOR["borde"],
                border_width=2 if activo else 1,
            )
        self._actualizar_ayuda()
        self._dibujar_vista()  # al recuperar, el fondo quitado se ve tenue

    def _actualizar_ayuda(self):
        texto = {"quitar": TEXTO_AYUDA_QUITAR, "recuperar": TEXTO_AYUDA_RECUPERAR}.get(
            self.modo_pincel, TEXTO_AYUDA_VISTA
        )
        self.label_ayuda.configure(text=texto)

    def _actualizar_botones_pincel(self):
        """El pincel solo se muestra al reemplazar el fondo (con silueta disponible
        y en formatos editables); deshacer / rehacer solo si hay algo que
        deshacer / rehacer."""
        if not hasattr(self, "botones_pincel"):
            return  # llamado mientras se arma la ventana
        disponible = (self.var_quitar_fondo.get() and self._editable()
                      and (self.imagen_base is None or self.mascara_base is not None))
        if not disponible and self.modo_pincel:
            self._alternar_pincel(None)
        if disponible:
            self.seccion_pincel.grid()
        else:
            self.seccion_pincel.grid_remove()
        habilitar(self.boton_deshacer, bool(self.trazos), "deshacer")
        habilitar(self.boton_rehacer, bool(self.trazos_deshechos), "rehacer")

    def _trazos_cambiaron(self):
        self.version_trazos += 1
        self._actualizar_botones_pincel()
        self._dibujar_vista()

    def _borrar_trazos(self):
        self.trazos, self.trazos_deshechos = [], []
        self._trazo_actual = None
        self._trazos_cambiaron()

    def _deshacer(self):
        if self.trazos:
            self.trazos_deshechos.append(self.trazos.pop())
            self._trazos_cambiaron()

    def _rehacer(self):
        if self.trazos_deshechos:
            self.trazos.append(self.trazos_deshechos.pop())
            self._trazos_cambiaron()

    def _atajo(self, accion):
        """Atajos de teclado, salvo que se este escribiendo en un campo."""
        if not isinstance(self.focus_get(), tkinter.Entry):
            accion()

    def _pinceladas_exportacion(self, ancho_px: int, alto_px: int) -> list[tuple[bool, Image.Image]]:
        """Lo pintado con el pincel, en las coordenadas de la foto exportada."""
        if not self.trazos:
            return []
        c = self.caja
        kx, ky = ancho_px / (c[2] - c[0]), alto_px / (c[3] - c[1])

        def a_recorte(x, y):
            gx, gy = girar_punto(x, y, self.angulo, self.centro_giro)
            return (gx - c[0]) * kx, (gy - c[1]) * ky

        return [
            (quitar, Image.fromarray((zonas * 255).astype(np.uint8)))
            for quitar, zonas in self._pinceladas((ancho_px, alto_px), a_recorte, kx)
        ]

    # =========================================================================
    # Encuadre y giro
    # =========================================================================

    def _girar_vista(self):
        """Tras cambiar el angulo: la vista previa se vuelve a girar al dibujarla
        (solo copias chicas, instantaneo). La foto completa se gira recien
        cuando hace falta, en _girar_foto_completa."""
        self._giradas = {}
        self.imagen_original = None  # la foto completa quedo desactualizada

    def _girar_foto_completa(self):
        """Gira la foto y el contorno a resolucion completa segun self.angulo (y
        vuelve a ubicar el rostro), si no esta hecho ya."""
        if self.imagen_original is not None:
            return
        self.imagen_original = girar(self.imagen_base, self.angulo, self.centro_giro)
        self.rostro = detectar_rostro(self.imagen_original)
        self.mascara = None
        if self.mascara_base is not None:
            self.mascara = girar(self.mascara_base, self.angulo, self.centro_giro, relleno=0)
        self.medidas = medidas_cabeza(self.rostro, self.mascara) if self.rostro else None

    def _encuadre_y_giro_auto(self):
        """Vuelve al giro y encuadre automaticos (descarta los ajustes manuales)."""
        if self.imagen_base is None:
            return
        self.angulo = self.angulo_auto if self._editable() else 0.0
        self._girar_vista()
        self._encuadrar_automatico()

    def _girar_manual(self, grados: float):
        # El giro es alrededor de los ojos, asi que la cara no se sale del encuadre
        if self.imagen_base is None:
            return
        self.angulo += grados
        self._girar_vista()
        self._dibujar_vista()

    def _encuadrar_automatico(self):
        if self.imagen_base is None:
            return
        self._girar_foto_completa()
        formato = self._formato_seleccionado()
        ancho_px, alto_px = tamano_px(formato)
        caja = encuadre_automatico(
            self.imagen_original,
            self.rostro,
            self.mascara,
            ancho_px / alto_px,
            formato,
            self._fraccion_letrero(len(self._lineas_vista(formato))),
        )
        self.encuadre_incompleto = not self._fijar_caja(caja, obligatoria=True)
        self._dibujar_vista()

    def _fijar_caja(self, caja, obligatoria: bool = False) -> bool:
        """
        Aplica un nuevo encuadre. En formatos sin edicion no puede salirse de la
        foto (el relleno blanco tambien seria una alteracion): se desplaza hacia
        adentro. Si ni asi cabe, devuelve False y solo se aplica si 'obligatoria'.
        """
        cabe = True
        if not self._editable():
            caja, cabe = caja_dentro(caja, *self.imagen_base.size)
        if cabe or obligatoria:
            self.caja = caja
        return cabe

    def _zoom(self, acercar: bool):
        """Acercar = encuadre mas chico, centrado en el mismo punto."""
        if self.caja is None:
            return
        factor = 1 / PASO_ZOOM if acercar else PASO_ZOOM
        izq, arriba, der, abajo = self.caja
        cx, cy = (izq + der) / 2, (arriba + abajo) / 2
        medio_ancho, medio_alto = (der - izq) / 2 * factor, (abajo - arriba) / 2 * factor
        # Si al alejar el encuadre ya no cabe en la foto (formatos sin edicion), no se aplica
        self._fijar_caja((cx - medio_ancho, cy - medio_alto, cx + medio_ancho, cy + medio_alto))
        self._dibujar_vista()

    def _mover_foto(self, dx: float, dy: float):
        """Mueve la foto dentro del recuadro, en fracciones del ancho/alto del
        encuadre (dx > 0 = foto hacia la derecha, dy > 0 = foto hacia abajo)."""
        if self.caja is None:
            return
        izq, arriba, der, abajo = self.caja
        mx, my = dx * (der - izq), dy * (abajo - arriba)
        # Mover la foto hacia la derecha = mover el encuadre hacia la izquierda
        self._fijar_caja((izq - mx, arriba - my, der - mx, abajo - my))
        self._dibujar_vista()

    def _mover_letrero(self, delta: float):
        """Sube (delta > 0) o baja el borde superior del recuadro de datos."""
        n_lineas = len(self._lineas_vista(self._formato_seleccionado()))
        if self.caja is None or n_lineas == 0:
            return
        fraccion = self._fraccion_letrero(n_lineas) + delta
        self.fraccion_letrero = min(max(fraccion, FRACCION_MINIMA), FRACCION_MAXIMA)
        self._dibujar_vista()

    # --- Mouse sobre la vista previa ------------------------------------------------

    def _y_en_vista(self, evento) -> float | None:
        """Posicion vertical del mouse dentro de la foto de la vista previa, de 0
        (borde superior) a 1 (inferior)."""
        if self.caja is None:
            return None
        return self._uv_en_vista(evento)[1]

    def _sobre_letrero(self, evento) -> bool:
        """True si el mouse esta sobre el recuadro de datos (o justo en su borde).
        Con la lupa el recuadro no se ve, asi que no se puede agarrar."""
        n_lineas = len(self._lineas_vista(self._formato_seleccionado()))
        y = self._y_en_vista(evento)
        if n_lineas == 0 or y is None or y > 1 or self._lupa[2] < 1:
            return False
        return y >= 1 - self._fraccion_letrero(n_lineas) - MARGEN_AGARRE_LETRERO

    def _cursor_vista(self, evento):
        """Cursor segun la zona: circulo con el pincel, flecha vertical sobre el
        recuadro de datos (se le cambia el alto) y cruz de mover sobre la foto."""
        if self.caja is None:
            return
        if self.modo_pincel:
            cursor = "circle"
        else:
            cursor = "sb_v_double_arrow" if self._sobre_letrero(evento) else "fleur"
        evento.widget.configure(cursor=cursor)

    def _inicio_arrastre(self, evento):
        self._ultimo_mouse = (evento.x, evento.y)
        self._arrastrando_letrero = False
        if self.modo_pincel:
            if self.caja is not None and (punto := self._evento_en_foto(evento)):
                radio_vista = float(self.slider_pincel.get())
                caja = self._caja_vista()  # con la lupa, el mismo pincel pinta mas fino
                radio_foto = radio_vista / self._ancho_vista * (caja[2] - caja[0])
                quitar = self.modo_pincel == "quitar"
                self._trazo_actual = (quitar, [punto[0]], [punto[1]], radio_vista, radio_foto)
                self._dibujar_vista()
            return
        self._arrastrando_letrero = self._sobre_letrero(evento)

    def _fin_arrastre(self, _evento=None):
        """Al soltar el mouse con el pincel: el trazo se aplica (el borde se ajusta
        por color) y queda en la lista para deshacer."""
        if self._trazo_actual is None:
            return
        quitar, puntos_foto, _, _, radio_foto = self._trazo_actual
        self._trazo_actual = None
        self.trazos.append((quitar, puntos_foto, radio_foto))
        self.trazos_deshechos.clear()  # un trazo nuevo descarta lo que se podia rehacer
        self._trazos_cambiaron()

    def _arrastre(self, evento):
        if self.caja is None or self._ultimo_mouse is None:
            return
        if self._trazo_actual is not None:
            if punto := self._evento_en_foto(evento):
                self._trazo_actual[1].append(punto[0])
                self._trazo_actual[2].append(punto[1])
                self._dibujar_vista()
            return
        if self.modo_pincel:
            return
        if self._arrastrando_letrero:
            # El borde superior del recuadro sigue al mouse; la foto no se mueve
            fraccion = 1 - self._y_en_vista(evento)
            self.fraccion_letrero = min(max(fraccion, FRACCION_MINIMA), FRACCION_MAXIMA)
            self._dibujar_vista()
            return
        dx = evento.x - self._ultimo_mouse[0]
        dy = evento.y - self._ultimo_mouse[1]
        self._ultimo_mouse = (evento.x, evento.y)
        # Pixeles de pantalla -> fraccion del encuadre (considera el escalado de
        # Windows y la lupa: la foto sigue al mouse)
        escala_pantalla = ctk.ScalingTracker.get_widget_scaling(self)
        lado = self._lupa[2]
        self._mover_foto(dx * lado / (self._ancho_vista * escala_pantalla),
                         dy * lado / (self._alto_vista * escala_pantalla))

    def _rueda(self, evento):
        if self.caja is None:
            return
        bajo_mouse = self.winfo_containing(evento.x_root, evento.y_root)
        if bajo_mouse is None or not str(bajo_mouse).startswith(str(self.label_preview)):
            return
        # Rueda hacia arriba = acercar. Con el pincel (o con Ctrl) es una lupa: no
        # cambia el encuadre
        if self.modo_pincel or evento.state & 0x4:
            self._usar_lupa(evento, acercar=evento.delta > 0)
        else:
            self._zoom(acercar=evento.delta > 0)

    # =========================================================================
    # Exportar
    # =========================================================================

    def _texto_letrero(self, formato: dict) -> tuple[list[str], str | None]:
        """
        Arma las lineas de texto para el letrero segun lo que pida el formato,
        validando que los campos requeridos esten completos.
        Devuelve (lineas, error). Si hay error, hay que detener la exportacion.
        """
        lineas = []
        if formato.get("requiere_nombre", False):
            nombres = self.entry_nombres.get().strip()
            apellidos = self.entry_apellidos.get().strip()
            if not nombres or not apellidos:
                return [], "Faltan los nombres y apellidos del recuadro."
            lineas.append(nombres.upper())
            lineas.append(apellidos.upper())
        if formato.get("requiere_rut", False):
            rut = self.entry_rut.get().strip()
            if not rut:
                return [], "Falta el RUT del recuadro."
            lineas.append(formatear_rut(rut))
        return lineas, None

    def exportar(self):
        if self.imagen_base is None or self._ocupado:
            return
        formato = self._formato_seleccionado()
        if formato.get("sin_edicion") and self.caja is not None:
            izq, arriba, der, abajo = self.caja
            if not (0 <= izq < der <= self.imagen_base.width and 0 <= arriba < abajo <= self.imagen_base.height):
                self.barra.mostrar_estado("Este formato no permite relleno. Acerca el encuadre o usa otra foto.", "error")
                return

        lineas_letrero, error = self._texto_letrero(formato)
        if error:
            # El error aparece junto a los campos que faltan
            self._ir_a_paso("ajustar")
            self.aviso_datos.mostrar(error, "error")
            self.aviso_datos.grid()
            vacio = next((e for e in (self.entry_nombres, self.entry_apellidos, self.entry_rut)
                          if e.winfo_manager() and not e.get().strip()), None)
            if vacio:
                vacio.focus_set()
            self.barra.mostrar_estado(error, "error")
            return
        # Los avisos (resolucion, medida, fondo) se muestran en el paso Exportar
        # antes de generar: si no se estaban viendo, primero se muestran
        if [a for a in self._avisos_exportacion(formato) if a[0] != "ok"] and self.paso != "exportar":
            self._ir_a_paso("exportar")
            self.barra.mostrar_estado("Revisa los avisos y vuelve a pulsar Generar y exportar.", "aviso")
            return

        ancho_px, alto_px = tamano_px(formato)
        digital = "px" in formato
        hoja = self._hoja_elegida()
        if digital:
            nombre_archivo = f"foto_digital_{ancho_px}x{alto_px}px.jpg"
        else:
            nombre_archivo = f"foto_{self._cm(formato['ancho_mm'] / 10)}x{self._cm(formato['alto_mm'] / 10)}cm"
            nombre_archivo += f"_hoja_{hoja}.jpg" if hoja else ".jpg"
        ruta_salida = filedialog.asksaveasfilename(
            title="Guardar foto digital" if digital else "Guardar foto lista para imprimir",
            defaultextension=".jpg",
            filetypes=[("JPEG", "*.jpg")],
            initialfile=nombre_archivo,
            initialdir=str(self.ultima_exportacion.parent) if self.ultima_exportacion else None,
        )
        if not ruta_salida:
            self.barra.mostrar_estado("Exportación cancelada.")
            return
        try:
            validar_destino(ruta_salida, self.ruta_foto)
        except (FotoInvalida, OSError) as error:
            self.barra.mostrar_estado(str(error) if isinstance(error, FotoInvalida) else MENSAJE_ERROR_GUARDAR, "error")
            return
        ruta_entrada = self.ruta_foto

        # El proceso corre en otro hilo para que la ventana no se congele. Ese hilo
        # no toca la interfaz (Tk no lo permite): deja el resultado en 'salida'
        # y _esperar_exportacion lo muestra cuando termina.
        salida = {}
        self._girar_foto_completa()  # por si se giro a mano desde el ultimo encuadre
        imagen, caja, mascara = self.imagen_original, self.caja, self.mascara
        procesar = None
        if self.var_quitar_fondo.get() and not formato.get("sin_edicion"):
            procesar = partial(
                quitar_fondo,
                color=self.color_fondo,
                mechones=self.var_mechones.get(),
                pinceladas=self._pinceladas_exportacion(ancho_px, alto_px),
            )
        fraccion = self._fraccion_letrero(len(lineas_letrero))
        cara = None
        if self.var_iluminacion.get() and self.rostro is not None and not formato.get("sin_edicion"):
            r = self.rostro
            cara = (r.x, r.y, r.ancho, r.alto)

        def trabajo():
            try:
                foto = imagen
                if cara is not None:
                    # Sobre la foto completa (no el recorte): las medidas de la piel
                    # y la exposicion salen igual que en la vista previa
                    foto = corregir_iluminacion(imagen, cara, mascara)
                resultado = generar_foto(foto, caja, ancho_px, alto_px, procesar,
                                         sin_edicion=formato.get("sin_edicion", False))
                if lineas_letrero:
                    resultado = agregar_letrero(resultado, lineas_letrero, fraccion)
                if digital:
                    peso = guardar_digital(resultado, ruta_salida, formato["peso_kb"], ruta_entrada=ruta_entrada)
                    salida["texto"] = f"{ancho_px}×{alto_px} px · {peso} KB"
                elif hoja:
                    columnas, filas, _ = copias_en_hoja(formato["ancho_mm"], formato["alto_mm"], hoja)
                    guardar_para_imprimir(hoja_de_copias(resultado, formato, hoja), ruta_salida, formato["dpi"], ruta_entrada=ruta_entrada)
                    salida["texto"] = f"Hoja {NOMBRE_HOJA[hoja]} con {columnas * filas} copias · {formato['dpi']} DPI"
                else:
                    guardar_para_imprimir(resultado, ruta_salida, formato["dpi"], ruta_entrada=ruta_entrada)
                    salida["texto"] = f"{ancho_px}×{alto_px} px · {formato['dpi']} DPI · sRGB"
            except Exception as error:
                salida["error"] = error

        self._ocupado = self._exportando = True
        self._actualizar_barra_estado()
        self.barra.mostrar_estado("Generando la foto…", ocupado=True)
        hilo = threading.Thread(target=trabajo, daemon=True)
        hilo.start()
        self._esperar_exportacion(hilo, salida, Path(ruta_salida))

    def _esperar_exportacion(self, hilo: threading.Thread, salida: dict, ruta: Path):
        if hilo.is_alive():
            self.after(100, self._esperar_exportacion, hilo, salida, ruta)
            return
        self._ocupado = self._exportando = False
        self._actualizar_barra_estado()
        if "error" in salida:
            registrar_excepcion(salida["error"])
            mensaje = MENSAJE_ERROR_GUARDAR if isinstance(salida["error"], OSError) else MENSAJE_ERROR_EXPORTAR
            if isinstance(salida["error"], FotoInvalida):
                mensaje = str(salida["error"])
            self._ir_a_paso("exportar")
            self._mostrar_avisos(self.avisos_exportar, [("error", mensaje)])
            self.barra.mostrar_estado("No se pudo exportar la foto.", "error")
            return
        self.ultima_exportacion = ruta
        self.label_resultado.configure(text=f"{ruta.name}\n{salida['texto']}")
        self.bloque_resultado.grid()
        self.barra.mostrar_estado(f"Foto exportada: {ruta.name}", "ok")

    def _abrir_carpeta_exportacion(self):
        if self.ultima_exportacion and self.ultima_exportacion.parent.exists():
            os.startfile(self.ultima_exportacion.parent)

    def _cerrar(self):
        if self._exportando:
            self.barra.mostrar_estado("Espera a que termine la exportación antes de cerrar.", "aviso")
            return
        self.destroy()


def _escribir_log(nivel: str, texto: str) -> Path:
    """Agrega una entrada a errores.log (junto al .exe, o en la carpeta del
    proyecto): fecha, nivel y detalle tecnico, sin datos personales."""
    carpeta = (
        Path(sys.executable).parent
        if getattr(sys, "frozen", False)
        else Path(__file__).resolve().parents[2]
    )
    ruta = carpeta / "errores.log"
    with open(ruta, "a", encoding="utf-8") as registro:
        registro.write(f"\n--- {datetime.now():%Y-%m-%d %H:%M:%S} · {nivel} ---\n")
        registro.write(texto.rstrip() + "\n")
    return ruta


def _registrar_error(tipo, valor, rastro) -> Path:
    detalle = tipo.__name__
    if isinstance(valor, OSError) and isinstance(valor.errno, int):
        detalle += f" (errno={valor.errno})"
    for frame, linea in traceback.walk_tb(rastro):
        detalle += f"\n  {frame.f_code.co_name}:{linea}"
    return _escribir_log("ERROR", detalle)


def registrar_excepcion(error: BaseException):
    """Guarda el detalle tecnico de un error ya mostrado al usuario con un mensaje simple."""
    try:
        _registrar_error(type(error), error, error.__traceback__)
    except OSError:
        pass


def registrar_aviso():
    try:
        _escribir_log("AVISO", "Configuración de formatos inválida; revisa config/formatos.json.")
    except OSError:
        pass


def iniciar():
    try:
        app = App()
    except FormatosInvalidos as error:
        # Sin formatos la app no sirve: se explica que arreglar y se cierra
        registrar_aviso()
        messagebox.showerror("No se pudieron cargar los formatos", f"{error}\n\nRevisa config/formatos.json.")
        return

    # Sin esto, en el .exe (sin consola) un error inesperado no se veria en
    # ninguna parte y el boton simplemente "no haria nada"
    def error_inesperado(tipo, valor, rastro):
        try:
            ruta = _registrar_error(tipo, valor, rastro)
            detalle = f"\n\nDetalle guardado en:\n{ruta}"
        except OSError:
            detalle = ""
        messagebox.showerror("Error inesperado", f"Ocurrió un error inesperado.{detalle}")

    app.report_callback_exception = error_inesperado
    app.mainloop()
