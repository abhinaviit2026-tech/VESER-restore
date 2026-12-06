@echo off
setlocal EnableExtensions
title VESER Launcher
cd /d "%~dp0"

rem Keep Python output readable on Windows consoles.
set "PYTHONIOENCODING=utf-8"
set "PYTHONUTF8=1"
set "JARVIS_STREAM_PORT=8766"
rem The phone gateway must reuse the UI's single VESPER brain/voice session.
set "VESPER_SHARED_BRIDGE=1"

set "ROOT=%~dp0"
rem Load local runtime secrets before any Python or Node process starts. These
rem values override stale keys in a parent shell or an older .env file.
if exist "%ROOT%.vesper-api.env" (
    for /f "usebackq tokens=1,* delims==" %%A in ("%ROOT%.vesper-api.env") do (
        set "%%A=%%B"
    )
)
if not defined QDRANT_URL set "VESPER_QDRANT_PATH=%ROOT%runtime\automation-memory"
set "PYTHON=%ROOT%jarvis_env\Scripts\python.exe"
rem Pass the verified project interpreter to the hidden UI-owned backend.
rem This prevents npm/Node from falling back to another global Python install.
set "VESPER_PYTHON=%PYTHON%"
rem The UI launcher uses the current Chrome profile and existing window.
set "VESPER_OPEN_UI=1"
set "VESPER_NATIVE_STDERR_FILTER=1"
set "TQDM_DISABLE=1"
set "UI_DIR=%ROOT%cursor"
set "UI_URL=http://127.0.0.1:5173"
set "LIVE_DIR=%ROOT%v"
set "LIVE_URL=http://127.0.0.1:3000"

echo.
echo  ================================================================
echo                         VESER LAUNCHER
echo  ================================================================
echo.

rem Install missing runtime dependencies before starting VESER.
call "%ROOT%install.bat" --no-pause
if errorlevel 1 goto :failed
if /i "%~1"=="--install-only" exit /b 0
if not defined JARVIS_TOKEN if exist "%ROOT%runtime\jarvis-token" set /p JARVIS_TOKEN=<"%ROOT%runtime\jarvis-token"
if exist "%ProgramFiles%\nodejs\node.exe" set "PATH=%ProgramFiles%\nodejs;%PATH%"

rem ---------- Pre-flight checks ----------
if not exist "%PYTHON%" (
    echo  [ERROR] Python environment was not found:
    echo          %PYTHON%
    echo.
    echo  Restore jarvis_env or update PYTHON in launch.bat.
    goto :failed
)

if not exist "%UI_DIR%\package.json" (
    echo  [ERROR] UI project was not found: %UI_DIR%
    goto :failed
)

if not exist "%LIVE_DIR%\package.json" (
    echo  [ERROR] Gemini Live project was not found: %LIVE_DIR%
    goto :failed
)

where npm.cmd >nul 2>&1
if errorlevel 1 (
    echo  [ERROR] Node.js/npm is not installed or is not in PATH.
    goto :failed
)
where node.exe >nul 2>&1
if errorlevel 1 (
    echo  [ERROR] Node.js is not installed or is not in PATH.
    goto :failed
)

if /i "%~1"=="--check" (
    "%PYTHON%" "%ROOT%scripts\automation_health.py" --compact
    echo  [OK] Python: %PYTHON%
    echo  [OK] UI:     %UI_DIR%
    echo  [OK] Live:   %LIVE_DIR%
    echo  [OK] npm is available.
    echo.
    echo  Launcher pre-flight check passed.
    exit /b 0
)

rem Install frontend packages only when they are missing.
if not exist "%UI_DIR%\node_modules\.bin\vite.cmd" (
    echo  [SETUP] Installing UI dependencies. This can take a few minutes...
    pushd "%UI_DIR%"
    call npm.cmd install
    if errorlevel 1 (
        popd
        echo  [ERROR] UI dependency installation failed.
        goto :failed
    )
    popd
)

if not exist "%LIVE_DIR%\node_modules\@google\genai" (
    echo  [SETUP] Installing Gemini Live dependencies...
    pushd "%LIVE_DIR%"
    call npm.cmd install
    if errorlevel 1 (
        popd
        echo  [ERROR] Gemini Live dependency installation failed.
        goto :failed
    )
    popd
)

rem ---------- Start the VESER stack ----------
rem npm run dev starts vesper.py itself as one hidden persistent backend.
rem Do not launch a second bridge/backend here.
call :start_stream
call :start_atlas
call :start_live
call :start_ai_gateway
call :start_python "JARVIS Command 5000" 5000 "%ROOT%jarvis_server.py"
call "%ROOT%scripts\start_automation_stack.bat"
call :start_ui

echo.
echo  Waiting for the VESPER voice bridge...
node "%ROOT%scripts\check-veser-launch.mjs" bridge 180
if errorlevel 1 (
    echo          Check %ROOT%runtime\vesper-ui-backend.log
)

echo  Checking VESER servers...
node "%ROOT%scripts\check-veser-launch.mjs" stack 45
set "STACK_RESULT=%errorlevel%"

if not "%STACK_RESULT%"=="0" goto :partial

rem Extra web tabs remain opt-in; the standalone Live server now always starts.
if /i "%~1"=="--full" (
    start "" "https://gemini.google.com"
    start "" "https://www.tradingview.com"
    start "" "https://www.youtube.com"
)

echo.
echo  ================================================================
echo   VESER is launched. The vesper.py backend runs hidden with the UI.
echo   UI:      %UI_URL%
echo   Live:    %LIVE_URL%
echo   Bridge:  ws://127.0.0.1:8765
echo   Command: http://127.0.0.1:5000
echo   Stream:  http://127.0.0.1:8766
echo   Calls:   ws://127.0.0.1:8770
echo   Atlas:   http://127.0.0.1:8771
if defined VESPER_CHECK_AI_GATEWAY echo   AI API:  http://127.0.0.1:%VESPER_AI_GATEWAY_PORT%
echo  ================================================================
echo.
exit /b 0

:start_python
set "SERVICE_TITLE=%~1"
set "SERVICE_PORT=%~2"
set "SERVICE_SCRIPT=%~3"
call :port_is_listening %SERVICE_PORT%
if not errorlevel 1 (
    echo  [LIVE] %SERVICE_TITLE% is already listening.
    exit /b 0
)
echo  [START] %SERVICE_TITLE%
start "%SERVICE_TITLE%" /D "%ROOT%" "%PYTHON%" "%SERVICE_SCRIPT%"
exit /b 0

:start_ui
call :port_is_listening 5173
if not errorlevel 1 (
    echo  [LIVE] VESER UI 5173 is already listening.
    call :port_is_listening 8765
    if errorlevel 1 (
        echo  [START] Existing UI has no voice bridge. Starting the backend...
        start "VESER Backend 8765" /D "%ROOT%" "%PYTHON%" -u "%ROOT%vesper.py" --ui-backend
    )
    powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%ROOT%scripts\vesper-windows-control.ps1" -Action focus
    exit /b 0
)
echo  [START] VESER UI 5173
start "VESER UI 5173" /D "%UI_DIR%" cmd.exe /k "npm.cmd run dev"
exit /b 0

:start_live
call :port_is_listening 3000
if not errorlevel 1 (
    echo  [LIVE] Gemini Live 3000 is already listening.
    exit /b 0
)
echo  [START] Gemini Live 3000
start "Gemini Live 3000" /D "%LIVE_DIR%" node.exe "%LIVE_DIR%\server.js"
exit /b 0

:start_stream
call :port_is_listening 8766
if not errorlevel 1 (
    echo  [LIVE] JARVIS Stream 8766 is already listening.
    exit /b 0
)
echo  [START] JARVIS Stream 8766
start "JARVIS Stream 8766" /D "%ROOT%" "%PYTHON%" "%ROOT%stream_server.py"
exit /b 0

:start_atlas
call :port_is_listening 8771
if not errorlevel 1 (
    echo  [LIVE] VESPER Atlas 8771 is already listening.
    exit /b 0
)
echo  [START] VESPER Atlas 8771
start "VESPER Atlas 8771" /D "%ROOT%" "%PYTHON%" -m uvicorn atlas_server:app --host 0.0.0.0 --port 8771
exit /b 0

:start_ai_gateway
set "VESPER_CHECK_AI_GATEWAY="
if not exist "%ROOT%gateway\.venv\Scripts\python.exe" goto :skip_ai_gateway
if not exist "%ROOT%gateway\.env" goto :skip_ai_gateway
set "VESPER_CHECK_AI_GATEWAY=1"
if not defined VESPER_AI_GATEWAY_PORT (
    set "VESPER_AI_GATEWAY_PORT=8080"
    if exist "%ROOT%.automation\activepieces\docker-compose.yml" (
        where docker >nul 2>&1 && set "VESPER_AI_GATEWAY_PORT=8081"
    )
)
call :port_is_listening %VESPER_AI_GATEWAY_PORT%
if not errorlevel 1 (
    echo  [LIVE] VESPER AI Gateway port %VESPER_AI_GATEWAY_PORT% is already listening.
    exit /b 0
)
echo  [START] VESPER AI Gateway %VESPER_AI_GATEWAY_PORT%
setlocal
rem Use the gateway's own Boolean DEBUG setting from gateway\.env.
set "DEBUG="
start "VESPER AI Gateway %VESPER_AI_GATEWAY_PORT%" /D "%ROOT%gateway" "%ROOT%gateway\.venv\Scripts\python.exe" -m uvicorn app.main:app --host 127.0.0.1 --port %VESPER_AI_GATEWAY_PORT%
endlocal
exit /b 0

:skip_ai_gateway
echo  [SKIP] AI Gateway setup is missing. Run gateway\run.bat to set it up.
exit /b 0

:port_is_listening
powershell.exe -NoProfile -ExecutionPolicy Bypass -Command ^
  "if (Get-NetTCPConnection -State Listen -LocalPort %~1 -ErrorAction SilentlyContinue) { exit 0 } else { exit 1 }" >nul 2>&1
exit /b %errorlevel%

:partial
echo.
echo  Some VESER services are unavailable. See the failed checks above.
if not defined VESPER_LAUNCH_NONINTERACTIVE pause
exit /b 1

:failed
echo.
echo  Launch stopped. Fix the error above and run launch.bat again.
echo.
if not defined VESPER_LAUNCH_NONINTERACTIVE pause
exit /b 1
