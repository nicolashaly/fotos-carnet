# Fotos Carnet

Aplicación de escritorio para Windows que convierte una foto común (por ejemplo, tomada con el celular) en una foto de documento lista para imprimir o subir a un trámite en línea: carnet, pasaporte, visa o licencia de conducir.

La app detecta el rostro, endereza la cabeza, encuadra según la norma de cada formato, reemplaza el fondo por un color liso, corrige la iluminación y, si el formato lo pide, agrega el recuadro con nombre y RUT.

**Hecha en:** Python, OpenCV, Pillow, NumPy y CustomTkinter, con pruebas automáticas y una versión portable (.exe) para Windows.

> Este repositorio es una copia pública del proyecto, para mostrar el código. El desarrollo sigue en un repositorio privado.

## Funciones

- **Encuadre automático** según la norma de cada formato: alto de la cabeza, espacio sobre el pelo y cara centrada. En los formatos que exigen una medida oficial en mm, la app muestra la medida en vivo.
- **Encuadre manual**: arrastrar la foto, zoom con la rueda del mouse o con los botones, y girar.
- **Reemplazo del fondo** por blanco, blanco hueso, gris claro, celeste, azul, rojo o cualquier otro color. Avisa si el formato no acepta el color elegido.
- **Pincel inteligente** para corregir el recorte del fondo:
  - **Quitar**: pintas lo que sobra del fondo.
  - **Recuperar**: el fondo quitado se ve tenue y pintas lo que falta de la persona.
  - En ambos modos el modelo ajusta el borde por color, así que no hace falta pintar con precisión.
  - Incluye lupa con la rueda del mouse, tamaño de pincel y deshacer/rehacer (↶ ↷, Ctrl+Z / Ctrl+Y).
- **Iluminación de estudio**: corrige la exposición y empareja el lado oscuro y el claro de la cara de forma natural.
- **Suavizado de mechones sueltos** en el contorno del pelo.
- **Recuadro de datos** con nombres, apellidos y RUT en Arial negrita. El texto se adapta solo al espacio, y la altura del recuadro se puede ajustar.
- **Formatos sin edición** (Canadá): solo permite recortar dentro de la imagen y redimensionar, sin enfoque ni relleno. Si falta espacio alrededor de la cabeza, hay que ajustar el encuadre o usar otra foto.
- **Exportación**:
  - **Foto sola** a 600 DPI con perfil de color sRGB.
  - **Hoja 10×15 cm o A4** con todas las copias que caben y líneas de corte.
  - **Foto digital** para trámites en línea, comprimida hasta el peso máximo exigido.
  - Si no se puede cumplir el rango de peso digital, muestra un error y conserva el archivo anterior. No permite sobrescribir la foto original ni cerrar normalmente mientras se exporta.
- **Arrastrar y soltar** una foto sobre la ventana. Acepta JPG, PNG, BMP y HEIC (iPhone).
- **Interfaz guiada en 4 pasos** (Foto → Formato → Ajustar → Exportar): la vista previa ocupa el centro y el panel derecho muestra solo las herramientas del paso actual. Los avisos aparecen junto a lo que corresponde, sin ventanas emergentes.

## Formatos incluidos

| Formato | Tamaño |
|---|---|
| Foto carnet | 3×4 cm (y 2×3, 2,5×3, 2,6×3,2, 3×3, 3,5×4, 3,5×4,5, 4×4, 4×5 o personalizado), con o sin nombre y RUT |
| Pasaporte Chile (consulado) | 4×5 cm |
| Visa Chile (extranjeros) | 5×5 cm |
| Visa España | 2,6×3,2 cm |
| Visa Schengen / Unión Europea | 3,5×4,5 cm |
| Pasaporte / visa Reino Unido | 3,5×4,5 cm |
| Visa China | 3,3×4,8 cm |
| Visa China digital | 420×560 px, 40–120 KB |
| Pasaporte EE. UU. | 5,1×5,1 cm (2×2 pulgadas) |
| Visa / pasaporte EE. UU. digital | 1200×1200 px, 54–240 KB |
| Pasaporte Canadá | 5×7 cm (sin edición) |
| Licencia de conducir (Chile) | 2,6×3,2 cm |

Los formatos se definen en [config/formatos.json](config/formatos.json). Para agregar uno nuevo basta con agregar una entrada a ese archivo, sin tocar el código. Las claves disponibles están documentadas en [src/core/formatos.py](src/core/formatos.py).

## Estructura del proyecto

```
id-photo/
├── main.py                  Punto de entrada (abre la ventana; también tiene una autoprueba sin ventana)
├── config/
│   └── formatos.json        Formatos de foto: tamaño, DPI, encuadre, fondos aceptados, etc.
├── models/
│   └── face_detection_yunet_2023mar.onnx   Modelo de detección de rostros (YuNet)
├── src/
│   ├── core/                Lógica de imagen, sin interfaz
│   │   ├── imagen.py        Abrir fotos, detectar rostro e inclinación, encuadrar, recortar,
│   │   │                    generar la foto final, hoja de copias y guardado (impreso / digital)
│   │   ├── fondo.py         Silueta de la persona, reemplazo del fondo, pincel inteligente
│   │   │                    (matting por color) y suavizado de mechones
│   │   ├── iluminacion.py   Corrección de iluminación tipo estudio (en espacio de color CIELAB)
│   │   ├── letrero.py       Recuadro con nombre y RUT (Arial negrita, tamaño automático)
│   │   └── formatos.py      Carga de formatos y conversión mm → píxeles
│   ├── gui/                 Interfaz (CustomTkinter)
│   │   ├── app.py           Ventana principal y estado: pasos, vista previa, inspector y exportación
│   │   ├── componentes.py   Piezas visuales: barra de pasos, zona para soltar, barra de estado, avisos
│   │   └── tema.py          Sistema visual: colores, tipografía, íconos y estilos de botón
│   └── utils/
│       └── rut.py           Formato del RUT chileno (12.345.678-K)
├── tests/
│   └── test_core.py         Pruebas de la lógica de imagen
├── empaquetar.bat           Genera la versión portable (.exe) con PyInstaller
├── requirements.txt         Dependencias de la app (versiones fijas)
└── requirements-dev.txt     + tests y compilación del .exe
```

## Herramientas y librerías

| Herramienta | Para qué se usa |
|---|---|
| **Python 3.14** | Lenguaje de la aplicación |
| **CustomTkinter** | Interfaz gráfica moderna sobre Tkinter |
| **tkinterdnd2** | Arrastrar y soltar archivos sobre la ventana |
| **Pillow** y **pillow-heif** | Abrir, editar y guardar imágenes (incluye HEIC de iPhone) |
| **OpenCV** | Detección de rostros con el modelo **YuNet**, giro y operaciones de imagen |
| **NumPy** | Cálculo sobre los píxeles |
| **rembg** (ONNX Runtime) | Quitar el fondo con IA. Usa los modelos **BRIA RMBG** (máxima calidad, para la exportación) y **u2net_human_seg** (rápido, para la vista previa) |
| **PyMatting** | Bordes finos del pelo: limpia el halo de color del fondo y ajusta el borde del pincel inteligente |
| **scikit-image** | Imagen de ejemplo para las pruebas |
| **PyInstaller** | Empaquetar la versión portable (.exe) |

Los modelos de fondo se descargan solos la primera vez que se usan (requiere internet esa vez).

> **Licencia de los modelos:** BRIA RMBG solo se puede usar con fines **no comerciales**. Si la app se usa comercialmente, hay que cambiarlo por un modelo con licencia comercial, por ejemplo BiRefNet (MIT).

## Instalación y uso (desarrollo)

Desde la carpeta del proyecto, en Windows:

```bash
python -m venv venv
```

```bash
venv\Scripts\pip install -r requirements-dev.txt
```

`requirements.txt` tiene solo lo que usa la app, con las versiones fijas que se probaron. `requirements-dev.txt` agrega lo necesario para los tests y para compilar el `.exe`.

```bash
venv\Scripts\python main.py
```

Uso básico:

1. Carga una foto o arrástrala a la ventana.
2. Elige el formato y completa los datos si el formato los pide.
3. Si hace falta, ajusta el encuadre o corrige el fondo con el pincel.
4. Elige "Foto sola" o una hoja en **Imprimir** y pulsa **Generar y exportar**.

Para imprimir, hazlo al **100 %** (sin "ajustar a la página") para que cada foto salga del tamaño exacto.

## Seguridad y datos personales

- **Fotos no confiables:** el formato real se detecta por el contenido del archivo, no por la extensión. Los archivos dañados dan un mensaje claro, sin cerrar la app. Se rechazan fotos de más de 100 MB o 250 megapíxeles, y las de más de 50 megapíxeles se reducen al abrirlas (límites en `src/core/imagen.py`).
- **Modelos de IA:** rembg los descarga por HTTPS y verifica su hash antes de usarlos.
- **Configuración:** `config/formatos.json` se valida al iniciar (tipos, rangos, colores, claves desconocidas). Los formatos con errores se omiten con un aviso; `px` requiere enteros JSON. El log registra un aviso genérico y el mensaje de configuración fatal se muestra en pantalla.
- **Datos personales:** no se guardan historiales. El log registra tipo de error, código de sistema y funciones/líneas, sin mensajes de excepciones, rutas ni datos de configuración. Los logs anteriores no se borran automáticamente y pueden contener información personal.
- **Guardado:** se codifica la foto antes de escribir un temporal `.foto-*.tmp` en la carpeta destino; el archivo anterior se reemplaza solo al completar la escritura. El temporal se elimina al terminar o fallar. Un cierre forzado puede dejarlo en disco; borrar no garantiza eliminación física en SSD. No se garantiza limpieza de memoria o swap del sistema.

## Pruebas

```bash
venv\Scripts\python -W ignore tests\test_core.py
```

Pruebas de regresión, sin modelos ni ventana:

```bash
venv\Scripts\python -B tests\test_fase1.py
```

## Versión portable (.exe)

```bash
empaquetar.bat
```

Se genera la carpeta `dist\FotosCarnet` con `FotosCarnet.exe` y sus archivos. Se puede copiar a cualquier PC con Windows sin instalar nada. Los modelos de fondo se descargan la primera vez a la carpeta `modelos` junto al `.exe`. Si ocurre un error inesperado, el detalle queda en `errores.log`, en la misma carpeta.

## Autor

Nicolás Haly Arroyo
