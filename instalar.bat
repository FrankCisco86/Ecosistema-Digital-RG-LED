@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo Instalando lo necesario, espera un momento...
where py >nul 2>nul
if %errorlevel%==0 (py -m pip install -r requirements.txt) else (python -m pip install -r requirements.txt)
echo.
echo Listo. Ahora abre iniciar.bat
pause
