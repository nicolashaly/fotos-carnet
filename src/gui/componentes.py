"""
Componentes visuales reutilizables de la interfaz (sin logica de imagen): barra
lateral con los pasos, zona para soltar la foto, barra de estado, avisos,
secciones del inspector, tooltips y botones que se repiten al mantenerlos.

El estado vive en la App (src/gui/app.py): estos componentes solo lo muestran
y avisan de los clics con los 'comando' que reciben.
"""

import tkinter

import customtkinter as ctk

from src.gui.tema import (
    ALTO_BOTON_GRANDE,
    ANCHO_SIDEBAR,
    COLOR,
    ESPACIO,
    LADO_BOTON_ICONO,
    RADIO,
    boton,
    boton_icono,
    fuente,
    icono,
)

RETARDO_TOOLTIP_MS = 500
RETARDO_REPETICION_MS, REPETICION_MS = 400, 50  # boton mantenido: espera y ritmo


class Tooltip:
    """Texto breve que aparece al dejar el mouse sobre un widget (para los
    botones que son solo un icono)."""

    def __init__(self, widget, texto: str):
        self.widget, self.texto = widget, texto
        self._ventana = None
        self._pendiente = None
        widget.bind("<Enter>", self._programar, add="+")
        widget.bind("<Leave>", self._ocultar, add="+")
        widget.bind("<ButtonPress>", self._ocultar, add="+")

    def _programar(self, _evento=None):
        self._pendiente = self.widget.after(RETARDO_TOOLTIP_MS, self._mostrar)

    def _mostrar(self):
        if self._ventana is not None:
            return
        x = self.widget.winfo_rootx() + self.widget.winfo_width() // 2
        y = self.widget.winfo_rooty() + self.widget.winfo_height() + 6
        self._ventana = ventana = tkinter.Toplevel(self.widget)
        ventana.wm_overrideredirect(True)
        ventana.attributes("-topmost", True)
        tkinter.Label(
            ventana, text=self.texto, bg=COLOR["texto"], fg=COLOR["superficie"],
            font=("Segoe UI", 9), padx=8, pady=4,
        ).pack()
        ventana.update_idletasks()
        ventana.wm_geometry(f"+{x - ventana.winfo_width() // 2}+{y}")

    def _ocultar(self, _evento=None):
        if self._pendiente:
            self.widget.after_cancel(self._pendiente)
            self._pendiente = None
        if self._ventana is not None:
            self._ventana.destroy()
            self._ventana = None


def con_tooltip(widget, texto: str):
    Tooltip(widget, texto)
    return widget


def habilitar(boton_ctk: ctk.CTkButton, activo: bool, icono_nombre: str | None = None):
    """Habilita o deshabilita un boton; si tiene icono, lo pinta gris al deshabilitarlo
    (asi el estado no depende solo del color del texto)."""
    opciones = {"state": "normal" if activo else "disabled"}
    if icono_nombre:
        opciones["image"] = icono(icono_nombre, 16, COLOR["texto"] if activo else COLOR["texto_3"])
    boton_ctk.configure(**opciones)


def repetible(boton_ctk: ctk.CTkButton, accion) -> ctk.CTkButton:
    """Hace que 'boton_ctk' ejecute 'accion' al presionarlo y la repita mientras
    se mantiene presionado (para no tener que hacer 20 clics)."""
    pendiente = {}

    def repetir(retardo):
        if boton_ctk.cget("state") == "disabled":
            return
        accion()
        pendiente["id"] = boton_ctk.after(retardo, repetir, REPETICION_MS)

    def soltar(_evento=None):
        if "id" in pendiente:
            boton_ctk.after_cancel(pendiente.pop("id"))

    boton_ctk.bind("<ButtonPress-1>", lambda _e: repetir(RETARDO_REPETICION_MS))
    boton_ctk.bind("<ButtonRelease-1>", soltar)
    boton_ctk.bind("<Leave>", soltar, add="+")  # si el mouse se sale, se detiene
    return boton_ctk


def boton_repetible(padre, icono_nombre: str, accion, ayuda: str) -> ctk.CTkButton:
    """Boton de icono que se repite al mantenerlo, con tooltip."""
    return con_tooltip(repetible(boton_icono(padre, icono_nombre), accion), ayuda)


def separador(padre) -> ctk.CTkFrame:
    return ctk.CTkFrame(padre, height=1, fg_color=COLOR["borde"], corner_radius=0)


class Aviso(ctk.CTkFrame):
    """Mensaje junto a lo que corresponde: 'info', 'ok', 'aviso' o 'error'. El
    tipo se ve por el icono y el texto, no solo por el color."""

    ESTILOS = {
        "info": ("info", COLOR["texto_2"], COLOR["campo"]),
        "ok": ("check", COLOR["verde"], COLOR["verde_suave"]),
        "aviso": ("aviso", COLOR["ambar"], COLOR["ambar_suave"]),
        "error": ("error", COLOR["rojo"], COLOR["rojo_suave"]),
    }

    def __init__(self, padre, ancho_texto: int = 215):
        super().__init__(padre, corner_radius=RADIO, fg_color=COLOR["campo"])
        self.grid_columnconfigure(1, weight=1)
        self._icono = ctk.CTkLabel(self, text="", width=18)
        self._icono.grid(row=0, column=0, padx=(10, 6), pady=8, sticky="n")
        self._texto = ctk.CTkLabel(
            self, text="", font=fuente("secundario"), justify="left", anchor="w",
            wraplength=ancho_texto,
        )
        self._texto.grid(row=0, column=1, padx=(0, 10), pady=8, sticky="w")

    def mostrar(self, texto: str, tipo: str = "info"):
        nombre_icono, color, fondo = self.ESTILOS[tipo]
        self.configure(fg_color=fondo)
        self._icono.configure(image=icono(nombre_icono, 16, color))
        self._texto.configure(text=texto, text_color=color if tipo != "info" else COLOR["texto_2"])


class Seccion(ctk.CTkFrame):
    """Bloque del inspector: titulo con icono y un cuerpo ('cuerpo') donde van
    los controles. Entre secciones solo hay una linea sutil (sin tarjetas)."""

    def __init__(self, padre, titulo: str, icono_nombre: str):
        super().__init__(padre, fg_color="transparent")
        self.grid_columnconfigure(0, weight=1)
        separador(self).grid(row=0, column=0, sticky="ew")
        ctk.CTkLabel(
            self, text=f"  {titulo}", image=icono(icono_nombre, 16), compound="left",
            font=fuente("seccion"), text_color=COLOR["texto"], anchor="w",
        ).grid(row=1, column=0, padx=2 * ESPACIO, pady=(12, 6), sticky="w")
        self.cuerpo = ctk.CTkFrame(self, fg_color="transparent", height=1)  # vacio no ocupa espacio
        self.cuerpo.grid(row=2, column=0, padx=2 * ESPACIO, pady=(0, 12), sticky="ew")
        self.cuerpo.grid_columnconfigure(1, weight=1)


def fila_control(padre, fila: int, texto: str, *botones) -> ctk.CTkLabel:
    """Fila 'Nombre ........ [b1] [b2]' del inspector. Devuelve la etiqueta."""
    etiqueta = ctk.CTkLabel(padre, text=texto, font=fuente("label"), text_color=COLOR["texto_2"], anchor="w")
    etiqueta.grid(row=fila, column=0, sticky="w", pady=3)
    # Los botones van alineados a la derecha en las columnas 2 a 5 (hasta 4 por fila)
    for i, b in enumerate(botones):
        b.grid(row=fila, column=6 - len(botones) + i, padx=(4, 0), pady=3)
    return etiqueta


class Sidebar(ctk.CTkFrame):
    """Barra lateral con el flujo de trabajo (Foto, Formato, Ajustar, Exportar).
    Cada paso muestra numero, icono y nombre; el activo lleva el indicador
    amarillo y el nombre en negrita, los completados un check en vez del numero."""

    def __init__(self, padre, pasos: list[tuple[str, str, str]], al_elegir):
        super().__init__(padre, width=ANCHO_SIDEBAR, corner_radius=0, fg_color=COLOR["superficie"])
        self.grid_propagate(False)
        self.grid_columnconfigure(0, weight=1)
        self._al_elegir = al_elegir

        marca = ctk.CTkFrame(self, fg_color="transparent")
        marca.grid(row=0, column=0, padx=2 * ESPACIO, pady=(3 * ESPACIO, 4 * ESPACIO), sticky="w")
        ctk.CTkLabel(
            marca, text="", image=icono("camara", 18), width=34, height=34,
            fg_color=COLOR["amarillo"], corner_radius=RADIO,
        ).pack(side="left")
        ctk.CTkLabel(marca, text="Fotos Carnet", font=fuente("app"), text_color=COLOR["texto"]).pack(
            side="left", padx=(10, 0)
        )

        ctk.CTkLabel(
            self, text="PASOS", font=fuente("ayuda"), text_color=COLOR["texto_3"], anchor="w"
        ).grid(row=1, column=0, padx=3 * ESPACIO, pady=(0, 4), sticky="w")

        self._filas = {}
        for i, (clave, nombre, nombre_icono) in enumerate(pasos, start=1):
            fila = ctk.CTkFrame(self, fg_color="transparent", corner_radius=RADIO, height=48)
            fila.grid(row=1 + i, column=0, padx=ESPACIO, pady=2, sticky="ew")
            fila.grid_propagate(False)
            fila.grid_columnconfigure(3, weight=1)
            fila.grid_rowconfigure(0, weight=1)
            indicador = ctk.CTkFrame(fila, width=4, height=28, corner_radius=2, fg_color="transparent")
            indicador.grid(row=0, column=0, padx=(4, 8))
            numero = ctk.CTkLabel(
                fila, text=str(i), width=26, height=26, corner_radius=13,
                font=fuente("label_fuerte"),
            )
            numero.grid(row=0, column=1)
            simbolo = ctk.CTkLabel(fila, text="", width=20)
            simbolo.grid(row=0, column=2, padx=(10, 6))
            texto = ctk.CTkLabel(fila, text=nombre, anchor="w")
            texto.grid(row=0, column=3, sticky="w")
            for widget in (fila, indicador, numero, simbolo, texto):
                widget.bind("<Button-1>", lambda _e, c=clave: self._clic(c))
                widget.bind("<Enter>", lambda _e, c=clave: self._hover(c, True))
                widget.bind("<Leave>", lambda _e, c=clave: self._hover(c, False))
            self._filas[clave] = {
                "fila": fila, "indicador": indicador, "numero": numero, "simbolo": simbolo,
                "texto": texto, "icono": nombre_icono, "n": i,
            }
        self._activo, self._completados, self._habilitados = None, set(), set()

        # Pie: pista discreta
        self.grid_rowconfigure(len(pasos) + 2, weight=1)
        ctk.CTkLabel(
            self, text="Ctrl+O abrir · Ctrl+Z deshacer", font=fuente("ayuda"),
            text_color=COLOR["texto_3"],
        ).grid(row=len(pasos) + 3, column=0, padx=2 * ESPACIO, pady=2 * ESPACIO, sticky="sw")

    def _clic(self, clave):
        if clave in self._habilitados:
            self._al_elegir(clave)

    def _hover(self, clave, dentro: bool):
        if clave in self._habilitados and clave != self._activo:
            self._filas[clave]["fila"].configure(fg_color=COLOR["hover"] if dentro else "transparent")

    def actualizar(self, activo: str, completados: set[str], habilitados: set[str]):
        self._activo, self._completados, self._habilitados = activo, completados, habilitados
        for clave, f in self._filas.items():
            es_activo = clave == activo
            habilitado = clave in habilitados
            completo = clave in completados and not es_activo
            color_texto = COLOR["texto"] if habilitado else COLOR["texto_3"]
            f["fila"].configure(fg_color=COLOR["amarillo_suave"] if es_activo else "transparent")
            f["indicador"].configure(fg_color=COLOR["amarillo_activo"] if es_activo else "transparent")
            # Completado: un check en vez del numero (texto, para no alternar
            # imagen / sin imagen en la misma etiqueta)
            f["numero"].configure(
                text="✓" if completo else str(f["n"]),
                fg_color=COLOR["verde_suave"] if completo else (
                    COLOR["amarillo"] if es_activo else COLOR["campo"]),
                text_color=COLOR["verde"] if completo else color_texto,
            )
            f["simbolo"].configure(image=icono(f["icono"], 16, color_texto))
            f["texto"].configure(
                font=fuente("label_fuerte") if es_activo else fuente("label"), text_color=color_texto
            )
            cursor = "hand2" if habilitado else "arrow"
            for widget in (f["fila"], f["numero"], f["simbolo"], f["texto"]):
                widget.configure(cursor=cursor)


class ZonaSoltar(ctk.CTkFrame):
    """Pantalla inicial: zona para soltar la foto, con el boton para elegirla."""

    def __init__(self, padre, al_elegir, formatos_texto: str):
        super().__init__(
            padre, fg_color=COLOR["superficie"], corner_radius=16, border_width=2,
            border_color=COLOR["borde"], width=460, height=380,
        )
        self.grid_propagate(False)
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure((0, 8), weight=1)
        ctk.CTkLabel(
            self, text="", image=icono("subir", 28), width=64, height=64, corner_radius=32,
            fg_color=COLOR["amarillo_suave"],
        ).grid(row=1, column=0, pady=(0, 2 * ESPACIO))
        ctk.CTkLabel(self, text="Arrastra una foto aquí", font=fuente("titulo"),
                     text_color=COLOR["texto"]).grid(row=2, column=0)
        ctk.CTkLabel(self, text="o", font=fuente("secundario"), text_color=COLOR["texto_3"]).grid(
            row=3, column=0, pady=4
        )
        boton(
            self, "Elegir foto", al_elegir, "primario", "foto", width=180, height=ALTO_BOTON_GRANDE,
            font=fuente("boton_grande"),
        ).grid(row=4, column=0)
        ctk.CTkLabel(self, text=formatos_texto, font=fuente("ayuda"), text_color=COLOR["texto_2"]).grid(
            row=5, column=0, pady=(2 * ESPACIO, 0)
        )
        self.aviso = Aviso(self, ancho_texto=340)
        self.aviso.grid(row=6, column=0, padx=3 * ESPACIO, pady=(2 * ESPACIO, 0))
        self.aviso.grid_remove()

    def resaltar(self, si: bool):
        """Mientras se arrastra un archivo encima, el borde se pone amarillo."""
        self.configure(border_color=COLOR["amarillo_activo"] if si else COLOR["borde"])


class BarraEstado(ctk.CTkFrame):
    """Barra inferior: datos utiles a la izquierda (vista, resolucion, formato,
    estado del proceso) y la accion principal a la derecha."""

    def __init__(self, padre):
        super().__init__(padre, height=60, corner_radius=0, fg_color=COLOR["superficie"])
        self.grid_propagate(False)
        self.grid_columnconfigure(4, weight=1)
        self.grid_rowconfigure(1, weight=1)
        separador(self).grid(row=0, column=0, columnspan=7, sticky="ew")

        def dato(columna):
            etiqueta = ctk.CTkLabel(self, text="", font=fuente("ayuda"), text_color=COLOR["texto_2"])
            etiqueta.grid(row=1, column=columna, padx=(2 * ESPACIO, 0), sticky="w")
            return etiqueta

        self.vista = dato(0)
        self.tecnico = dato(1)
        self.formato = dato(2)
        self.progreso = ctk.CTkProgressBar(
            self, width=90, height=4, mode="indeterminate", progress_color=COLOR["amarillo_activo"],
            fg_color=COLOR["borde"],
        )
        self.estado = ctk.CTkLabel(self, text="", font=fuente("secundario"), text_color=COLOR["texto_2"],
                                   anchor="w")
        self.estado.grid(row=1, column=4, padx=(2 * ESPACIO, 0), sticky="ew")
        # Boton principal: su texto y accion los pone la App segun el paso
        self.boton = boton(
            self, "", None, "primario", "flecha", width=230, compound="right",
            height=ALTO_BOTON_GRANDE, font=fuente("boton_grande"),
        )
        self.boton.grid(row=1, column=6, padx=2 * ESPACIO)
        self.tipo = "info"

    def mostrar_estado(self, texto: str, tipo: str = "info", ocupado: bool = False):
        self.tipo = tipo
        color = {"info": COLOR["texto_2"], "ok": COLOR["verde"], "aviso": COLOR["ambar"],
                 "error": COLOR["rojo"]}[tipo]
        self.estado.configure(text=texto, text_color=color)
        if ocupado:
            self.progreso.grid(row=1, column=3, padx=(2 * ESPACIO, 0))
            self.progreso.start()
        else:
            self.progreso.stop()
            self.progreso.grid_remove()

    def datos(self, vista: str = "", tecnico: str = "", formato: str = ""):
        for etiqueta, texto in ((self.vista, vista), (self.tecnico, tecnico), (self.formato, formato)):
            etiqueta.configure(text=texto)
            if texto:
                etiqueta.grid()
            else:
                etiqueta.grid_remove()


class BarraVista(ctk.CTkFrame):
    """Controles discretos de la vista previa (abajo, sobre el lienzo): alejar,
    porcentaje, acercar y ajustar a la ventana. Solo cambian lo que se ve."""

    def __init__(self, padre, al_alejar, al_acercar, al_ajustar):
        super().__init__(padre, fg_color=COLOR["superficie"], corner_radius=RADIO, border_width=1,
                         border_color=COLOR["borde"])
        opciones = {"border_width": 0, "fg_color": "transparent", "width": LADO_BOTON_ICONO - 2,
                    "height": LADO_BOTON_ICONO - 2}
        con_tooltip(boton_icono(self, "alejar", al_alejar, **opciones), "Alejar vista").pack(
            side="left", padx=(4, 0), pady=4)
        self.porcentaje = ctk.CTkLabel(self, text="100 %", width=52, font=fuente("secundario"),
                                       text_color=COLOR["texto"])
        self.porcentaje.pack(side="left")
        con_tooltip(boton_icono(self, "acercar", al_acercar, **opciones), "Acercar vista").pack(
            side="left")
        ctk.CTkFrame(self, width=1, height=20, fg_color=COLOR["borde"]).pack(side="left", padx=4)
        con_tooltip(boton_icono(self, "ajustar_vista", al_ajustar, **opciones),
                    "Ajustar a la ventana").pack(side="left", padx=(0, 4))
