@echo off
REM ===========================================================================
REM  One-click launcher for the VESPER AI Gateway (Windows).
REM  Does EVERYTHING: venv, deps, .env, DB migrate, API key, server.
REM  Configure GEMINI_API_KEY in .env before starting.
REM  Double-click this file, or run:  run.bat
REM ===========================================================================
setlocal
cd /d "%~dp0"

set "PORT=8080"
set "PY=.venv\Scripts\python.exe"

echo [1/5] virtualenv...
if not exist "%PY%" python -m venv .venv

echo [2/5] .env...
if not exist ".env" copy ".env.example" ".env" >nul

echo [3/5] installing dependencies...
"%PY%" -m pip install -q -r requirements.txt

echo [4/5] applying database migrations...
"%PY%" -m alembic upgrade head

"%PY%" -m scripts.ensure_key

echo [5/5] starting gateway on http://localhost:%PORT%
echo       Your API key is in API_KEY.txt
"%PY%" -m uvicorn app.main:app --host 0.0.0.0 --port %PORT%

endlocal
