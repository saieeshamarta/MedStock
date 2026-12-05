@echo off
setlocal
cd /d "%~dp0"
title MedStock - Install Corrected Project
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0install_medstock.ps1"
if errorlevel 1 echo Installation stopped. Read the message above; your credentials were not replaced.
pause
