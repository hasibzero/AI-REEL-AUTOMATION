@echo off
REM Stop all AI Reel services - double click this file.
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0ai-reel.ps1" -Action stop
echo.
pause
