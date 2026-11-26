"""Pruebas de regresión, sin modelos ni ventana: python -B tests/test_fase1.py."""

import errno
import os
import sys
import tempfile
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import numpy as np
from PIL import Image, ImageFilter

from src.core import imagen
from src.core.formatos import cargar_formatos, errores_formato
from src.gui import app


class Fase1(unittest.TestCase):
    def setUp(self):
        self.temporal = tempfile.TemporaryDirectory(dir=ROOT)
        self.addCleanup(self.temporal.cleanup)
        self.carpeta = Path(self.temporal.name)
        self.foto = Image.fromarray(np.random.default_rng(123).integers(
            0, 256, (140, 100, 3), dtype=np.uint8))
        self.destino = self.carpeta / "salida á.jpg"
        self.destino.write_bytes(b"destino previo")

    def test_sin_edicion_y_editable(self):
        for caja, tamano in [((0, 0, 100, 140), (100, 140)), ((10, 10, 90, 130), (40, 60))]:
            esperado = imagen.recortar_caja(self.foto, caja, *tamano)
            real = imagen.generar_foto(self.foto, caja, *tamano, sin_edicion=True)
            np.testing.assert_array_equal(np.asarray(real), np.asarray(esperado))
            editable = imagen.generar_foto(self.foto, caja, *tamano)
            np.testing.assert_array_equal(np.asarray(editable), np.asarray(
                esperado.filter(ImageFilter.UnsharpMask(radius=1.2, percent=50, threshold=3))))
        for caja in [(-1, 0, 100, 140), (0, 0, 101, 140), (0, 0, 100, 141)]:
            with self.assertRaises(imagen.FotoInvalida):
                imagen.generar_foto(self.foto, caja, 100, 140, sin_edicion=True)
        with self.assertRaises(imagen.FotoInvalida):
            imagen.generar_foto(self.foto, (0, 0, 100, 140), 100, 140,
                                lambda foto: foto, sin_edicion=True)

    def test_digital_usa_calidad_100_si_95_no_alcanza_el_minimo(self):
        import io

        from PIL import ImageCms

        perfil = ImageCms.ImageCmsProfile(imagen._SRGB).tobytes()

        def peso(calidad):
            buffer = io.BytesIO()
            self.foto.save(buffer, "JPEG", quality=calidad, dpi=(300, 300), icc_profile=perfil)
            return len(buffer.getvalue())

        p95, p100 = peso(95), peso(100)
        self.assertLess(p95, p100)
        minimo = (p95 + p100) / 2 / 1024  # 95 no llega, 100 si
        imagen.guardar_digital(self.foto, str(self.destino), (minimo, p100 / 1024 + 1))
        self.assertEqual(self.destino.stat().st_size, p100)

    def test_digital_imposible_preserva_destino(self):
        for foto, limites in [(self.foto.resize((420, 560)), (1, 5)),
                              (Image.new("RGB", (420, 560), "white"), (40, 120))]:
            with self.assertRaises(imagen.FotoInvalida):
                imagen.guardar_digital(foto, str(self.destino), limites)
            self.assertEqual(self.destino.read_bytes(), b"destino previo")
        nuevo = self.carpeta / "nuevo.jpg"
        with self.assertRaises(imagen.FotoInvalida):
            imagen.guardar_digital(Image.new("RGB", (420, 560), "white"), str(nuevo), (40, 120))
        self.assertFalse(nuevo.exists())

    def test_digital_valido_y_limites_exactos(self):
        imagen.guardar_digital(self.foto, str(self.destino), (1, 120))
        with Image.open(self.destino) as guardada:
            self.assertEqual(guardada.size, self.foto.size)
            self.assertTrue(guardada.info["icc_profile"])
        for limites in [(0, 120), (120, 1), (1, float("inf")), (float("nan"), 120)]:
            with self.assertRaises(imagen.FotoInvalida):
                imagen.guardar_digital(self.foto, str(self.destino), limites)
        # Un JPEG de 1536 bytes se muestra como 2 KB, pero no alcanza un minimo de 2 KB.
        with patch.object(Image.Image, "save", side_effect=lambda buffer, *a, **kw: buffer.write(b"x" * 1536)):
            with self.assertRaises(imagen.FotoInvalida):
                imagen.guardar_digital(self.foto, str(self.destino), (2, 3))

    def test_guardado_atomico_fallos_y_metadatos(self):
        crear_temporal = imagen.tempfile.NamedTemporaryFile

        def escritura_fallida(**kwargs):
            archivo = crear_temporal(**kwargs)
            escribir = archivo.write

            def fallar(datos):
                escribir(datos[:8])
                raise OSError(errno.ENOSPC, "escritura parcial")

            archivo.write = fallar
            return archivo

        for guardar in [lambda: imagen.guardar_para_imprimir(self.foto, str(self.destino), 600),
                        lambda: imagen.guardar_digital(self.foto, str(self.destino), (1, 120))]:
            for punto in ["fsync", "replace"]:
                with patch.object(imagen.os, punto, side_effect=OSError(errno.ENOSPC, "disco lleno")):
                    with self.assertRaises(OSError):
                        guardar()
                self.assertEqual(self.destino.read_bytes(), b"destino previo")
                self.assertEqual(list(self.carpeta.glob(".foto-*.tmp")), [])
            with patch.object(Image.Image, "save", side_effect=OSError("codificacion")):
                with self.assertRaises(OSError):
                    guardar()
            self.assertEqual(self.destino.read_bytes(), b"destino previo")
            with patch.object(imagen.tempfile, "NamedTemporaryFile", side_effect=escritura_fallida):
                with self.assertRaises(OSError):
                    guardar()
            self.assertEqual(self.destino.read_bytes(), b"destino previo")
            self.assertEqual(list(self.carpeta.glob(".foto-*.tmp")), [])
        imagen.guardar_para_imprimir(self.foto, str(self.destino), 600)
        with Image.open(self.destino) as guardada:
            self.assertEqual(guardada.info["dpi"], (600, 600))
            self.assertTrue(guardada.info["icc_profile"])
        self.assertEqual(list(self.carpeta.glob(".foto-*.tmp")), [])

    def test_fuente_protegida_incluye_enlaces(self):
        fuente = self.carpeta / "original.jpg"
        fuente.write_bytes(b"original")
        enlace = self.carpeta / "enlace.jpg"
        os.link(fuente, enlace)
        for destino in [fuente, fuente.parent / "." / fuente.name, enlace]:
            for guardar in [lambda: imagen.guardar_para_imprimir(self.foto, str(destino), 600, ruta_entrada=fuente),
                            lambda: imagen.guardar_digital(self.foto, str(destino), (1, 120), ruta_entrada=fuente)]:
                with self.assertRaises(imagen.FotoInvalida):
                    guardar()
            self.assertEqual(fuente.read_bytes(), b"original")

    def test_configuracion_px(self):
        formato = cargar_formatos()["pasaporte_us_digital"]
        self.assertEqual(errores_formato("audit", formato), [])
        for px in [[1200.0, 1200], [1200, 1200.0], [True, 1200], ["1200", 1200]]:
            self.assertTrue(errores_formato("audit", formato | {"px": px}))

    def test_autoprueba_no_sobrescribe_fuente(self):
        from main import _autoprueba

        with patch("src.core.fondo.mascara_persona") as mascara:
            with self.assertRaises(imagen.FotoInvalida):
                _autoprueba(str(self.destino), str(self.destino))
        mascara.assert_not_called()
        self.assertEqual(self.destino.read_bytes(), b"destino previo")

    def test_log_sin_datos_personales(self):
        def fallar():
            raise PermissionError(errno.EACCES, "AUDIT_PERSON 123456785 12.345.678-5", r"C:\Users\AUDIT_PERSON\Pictures")
        try:
            fallar()
        except PermissionError as error:
            with patch.object(app, "_escribir_log") as escribir:
                app._registrar_error(type(error), error, error.__traceback__)
            texto = escribir.call_args.args[1]
        self.assertIn("PermissionError", texto)
        self.assertIn("errno=13", texto)
        self.assertIn("fallar:", texto)
        for dato in ["AUDIT_PERSON", "123456785", "12.345.678-5", "Pictures", "Users"]:
            self.assertNotIn(dato, texto)
        with patch.object(app, "_escribir_log") as escribir:
            app.registrar_aviso()
        self.assertIn("formatos.json", escribir.call_args.args[1])

    def test_detector_serializado(self):
        class Detector:
            def setInputSize(self, size):
                self.size = size
                time.sleep(.01)

            def detect(self, rgb):
                assert self.size == (rgb.shape[1], rgb.shape[0]), "cambio concurrente de tamano"
                return None, None

        with patch.object(imagen, "_detector", Detector()), ThreadPoolExecutor(2) as pool:
            for _ in range(5):
                llamadas = [pool.submit(imagen._detectar, Image.new("RGB", (80, 100))),
                            pool.submit(imagen.contar_rostros, Image.new("RGB", (100, 80)))]
                self.assertIsNone(llamadas[0].result(timeout=2))
                self.assertEqual(llamadas[1].result(timeout=2), 0)

    def test_gui_sin_edicion_y_cierre(self):
        formato = cargar_formatos()["pasaporte_canada"] | {"dpi": 72}
        resultado = []

        def esperar(hilo, salida, ruta):
            hilo.join(timeout=5)
            self.assertFalse(hilo.is_alive())
            resultado.append(salida)

        estado = SimpleNamespace(
            imagen_base=self.foto, imagen_original=self.foto, mascara=None, rostro=None,
            caja=(0, 0, 100, 140), _ocupado=False, _exportando=False, ruta_foto=None,
            ultima_exportacion=None, paso="exportar", barra=Mock(), destroy=Mock(),
            var_quitar_fondo=Mock(), var_iluminacion=Mock(),
            _formato_seleccionado=lambda: formato, _texto_letrero=lambda f: ([], None),
            _avisos_exportacion=lambda f: [], _hoja_elegida=lambda: None,
            _cm=str, _girar_foto_completa=lambda: None, _fraccion_letrero=lambda n: 0,
            _actualizar_barra_estado=lambda: None, _esperar_exportacion=esperar,
        )
        estado.var_quitar_fondo.get.return_value = True
        estado.var_iluminacion.get.return_value = True
        with patch.object(app.filedialog, "asksaveasfilename", return_value=str(self.destino)), \
             patch.object(app, "quitar_fondo") as fondo, \
             patch.object(app, "corregir_iluminacion") as luz, \
             patch.object(app, "generar_foto", wraps=imagen.generar_foto) as generar:
            app.App.exportar(estado)
        self.assertNotIn("error", resultado[0])
        self.assertTrue(generar.call_args.kwargs["sin_edicion"])
        fondo.assert_not_called()
        luz.assert_not_called()
        app.App._cerrar(estado)
        estado.destroy.assert_not_called()
        estado._exportando = False
        app.App._cerrar(estado)
        estado.destroy.assert_called_once()
        estado._ocupado = False
        estado.ruta_foto = self.destino
        with patch.object(app.filedialog, "asksaveasfilename", return_value=str(self.destino)), \
             patch.object(app, "generar_foto") as generar:
            app.App.exportar(estado)
        generar.assert_not_called()
        self.assertFalse(estado._exportando)
        estado.caja = (-1, 0, 100, 140)
        with patch.object(app.filedialog, "asksaveasfilename") as dialogo:
            app.App.exportar(estado)
        dialogo.assert_not_called()


if __name__ == "__main__":
    unittest.main()
