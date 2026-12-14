@echo off
cd /d "%~dp0"
if not exist simulador_nodos.py goto falta
if not exist certs\certificado.pem.crt goto falta
if not exist certs\clave_privada.pem.key goto falta
py -m pip install playwright paho-mqtt
if errorlevel 1 goto fin
py -m playwright install chromium
if errorlevel 1 goto fin
set "N=10"
set /p "N=Numero de pruebas (10 piloto / 50 lote formal): "
if "%N%"=="10" goto ejecutar
if "%N%"=="50" goto ejecutar
echo Selecciona 10 o 50.
goto fin
:ejecutar
py qa1_panel.py --pruebas %N%
goto fin
:falta
echo Extrae todos los archivos junto a simulador_nodos.py y certs.
:fin
pause
