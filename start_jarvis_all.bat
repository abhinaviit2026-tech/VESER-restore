@echo off
title JARVIS Launcher
cd /d "%~dp0"

REM ===== Fix Windows console emoji crash (UTF-8) =====
set PYTHONIOENCODING=utf-8
set PYTHONUTF8=1

REM ===== Shared auth token (MUST match the token in the Android app) =====
if not defined JARVIS_TOKEN if exist "runtime\jarvis-token" set /p JARVIS_TOKEN=<"runtime\jarvis-token"

echo.
echo  ================================================================
echo    JARVIS  ^|  Remote control over Tailscale
echo  ================================================================
echo.
echo    PC Tailscale IP : 100.78.198.61
echo.
echo    In the app enter:
echo       IP     :  100.78.198.61:5000
echo       Token  :  %JARVIS_TOKEN%
echo.
echo    Starting VESER UI/backend + command + screen servers...
echo    (Keep all windows open while using the app.)
echo.
echo    NOTE: Screen must stay UNLOCKED for screen mirror to work.
echo  ================================================================
echo.

REM ===== Cursor UI; npm starts vesper.py hidden and owns port 8765 =====
if exist "cursor\node_modules" (
    start "VESER Cursor UI" cmd /k "cd /d %~dp0cursor && npm run dev"
) else (
    echo  Cursor UI dependencies missing. Run start_vesper_ui.bat once to install them.
)

timeout /t 2 >nul

REM ===== Android command server (port 5000, forwards into VESER bridge) =====
start "JARVIS Server 5000" cmd /k "jarvis_env\Scripts\python.exe jarvis_server.py"

REM small gap so the two windows don't fight over the console
timeout /t 2 >nul

REM ===== Screen-stream server (port 8766) =====
set JARVIS_STREAM_PORT=8766
start "JARVIS Stream 8766" cmd /k "jarvis_env\Scripts\python.exe stream_server.py"

echo  All servers launched. You can minimize this window.
timeout /t 6 >nul
