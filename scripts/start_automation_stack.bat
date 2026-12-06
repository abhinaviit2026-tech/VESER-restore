@echo off
setlocal EnableExtensions
for %%I in ("%~dp0..") do set "ROOT=%%~fI\"
set "PYTHON=%ROOT%jarvis_env\Scripts\python.exe"

if not exist "%PYTHON%" exit /b 0

echo  [CHECK] Automation components
"%PYTHON%" "%~dp0automation_health.py" --compact

rem Start Temporal only when the official CLI has already been installed.
where temporal >nul 2>&1
if not errorlevel 1 (
  powershell.exe -NoProfile -Command "if (Get-NetTCPConnection -State Listen -LocalPort 7233 -ErrorAction SilentlyContinue) { exit 0 } else { exit 1 }" >nul 2>&1
  if errorlevel 1 (
    echo  [START] Temporal development service
    start "VESPER Temporal 7233" /D "%ROOT%" temporal server start-dev --ip 127.0.0.1 --db-filename "%ROOT%runtime\vesper-temporal.db"
  ) else (
    echo  [LIVE] Temporal development service
  )
) else (
  echo  [SKIP] Temporal server: install the official Temporal CLI first.
)

rem Activepieces and OpenHands are intentionally started only from checked-out
rem official repositories. Both need Docker/WSL2 and account/runtime setup.
where docker >nul 2>&1
if errorlevel 1 (
  echo  [SKIP] Activepieces/OpenHands: Docker Desktop is not installed.
  exit /b 0
)

if exist "%ROOT%.automation\activepieces\docker-compose.yml" (
  echo  [START] Activepieces
  docker compose -p vesper-activepieces -f "%ROOT%.automation\activepieces\docker-compose.yml" up -d
) else (
  echo  [SKIP] Activepieces repo not bootstrapped. Run scripts\setup_automation_stack.ps1.
)

if exist "%ROOT%.automation\openhands\package.json" (
  echo  [START] OpenHands
  start "VESPER OpenHands" /D "%ROOT%.automation\openhands" cmd.exe /k npm.cmd --prefix "%ROOT%.automation\openhands" run dev
) else (
  echo  [SKIP] OpenHands repo not bootstrapped. Run scripts\setup_automation_stack.ps1.
)
exit /b 0
