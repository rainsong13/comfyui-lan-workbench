@echo off
title AI Image Generator - Stop
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0stop.ps1"
echo.
echo Press any key to close this window...
pause >nul
