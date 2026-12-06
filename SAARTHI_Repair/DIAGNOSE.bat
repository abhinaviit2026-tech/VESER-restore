@echo off
cd /d "%~dp0"
if not exist ".gemini-key" call SET_KEY.bat
if not exist ".gemini-key" exit /b 1
where py >nul 2>nul
if errorlevel 1 (set "PY=python") else (set "PY=py -3")
if not exist .venv\Scripts\python.exe %PY% -m venv .venv
if errorlevel 1 goto end
.venv\Scripts\python.exe -m pip install -r requirements.txt
if errorlevel 1 goto end
.venv\Scripts\python.exe diagnose.py
:end
pause
