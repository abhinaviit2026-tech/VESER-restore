@echo off
title InstaAPI Tray
:: Start tray silently (no console window)
start "" pythonw "%~dp0tray.py"
timeout /t 2 /nobreak >nul
echo InstaAPI started in background. Check system tray (bottom-right).
timeout /t 3 /nobreak >nul
