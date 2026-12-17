@echo off
chcp 65001 >nul
cd /d "%~dp0"
title RG Led - Punto de venta
where py >nul 2>nul
if %errorlevel%==0 (py app.py) else (python app.py)
if errorlevel 1 pause
