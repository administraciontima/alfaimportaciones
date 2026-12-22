@echo off
chcp 65001 >nul
title MESH ALFA - Extractor de Diagnostico y Preparacion (29 Columnas)
cd /d "%~dp0"
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0mesh_alfa.ps1"
echo.
pause
