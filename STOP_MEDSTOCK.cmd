@echo off
setlocal
cd /d "%~dp0"
title MedStock - Stop
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0medstock_windows.ps1" -Action stop
pause
