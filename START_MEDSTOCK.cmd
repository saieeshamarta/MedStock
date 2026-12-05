@echo off
setlocal
cd /d "%~dp0"
title MedStock - Six Agent Network
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0medstock_windows.ps1" -Action start
if errorlevel 1 echo MedStock stopped with an error. Read the message above.
pause
