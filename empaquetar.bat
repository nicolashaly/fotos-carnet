@echo off
REM Genera la version portable en dist\FotosCarnet (carpeta con FotosCarnet.exe).
REM Requiere el entorno virtual con las dependencias y pyinstaller instalados:
REM   venv\Scripts\pip install -r requirements-dev.txt
REM Los modelos de fondo NO se incluyen: se descargan la primera vez que se usan,
REM a la carpeta "modelos" junto al .exe (la carpeta queda portable despues).
venv\Scripts\pyinstaller --noconfirm --clean --windowed --name FotosCarnet ^
  --add-data "config;config" ^
  --add-data "models;models" ^
  --collect-submodules rembg ^
  --collect-data pymatting ^
  --copy-metadata pymatting ^
  --copy-metadata rembg ^
  --collect-all pillow_heif ^
  --exclude-module pytest ^
  main.py
