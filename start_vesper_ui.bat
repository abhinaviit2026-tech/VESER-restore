@echo off
REM ====================================================================
REM  VESPER Web UI launcher
REM  Starts the React/Vite UI (cursor, :5173). Its npm launcher starts
REM  vesper.py itself as a hidden persistent backend on ws://:8765.
REM ====================================================================
setlocal
cd /d "%~dp0"

echo [VESPER] Starting web UI (cursor) ...
cd cursor
if not exist node_modules (
    echo [VESPER] Installing UI dependencies (first run, this takes a few minutes) ...
    call npm install
)
start "VESPER UI" cmd /k npm run dev

echo.
echo [VESPER] UI started; vesper.py is running hidden behind it.
echo         Backend: ws://127.0.0.1:8765
echo         UI:     http://localhost:5173  (open in your browser)
echo.
echo Say "Wake up" or "Wake up Vesper, Daddy's home", or click the orb to start voice.
echo Use Shut down Vesper in the bottom corner to stop the stack.
endlocal
