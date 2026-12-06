@echo off
title InstaAPI - Install as Background Service
color 0A
echo.
echo  ================================================
echo    InstaAPI - Background Service Installer
echo  ================================================
echo.

set "SCRIPT_DIR=%~dp0"
set "PYTHONW=%LOCALAPPDATA%\Programs\Python\Python312\pythonw.exe"

:: Check pythonw
if not exist "%PYTHONW%" (
    :: Try where python is
    for /f "tokens=*" %%i in ('where python 2^>nul') do (
        set "PYTHONPATH=%%i"
        set "PYTHONW=%%~dpi\pythonw.exe"
    )
)

echo [1/3] Checking dependencies...
python -m pip install pystray plyer pillow fastapi uvicorn instagrapi --quiet
echo      Done!
echo.

echo [2/3] Creating desktop shortcut...
powershell -Command ^
  "$ws = New-Object -ComObject WScript.Shell; $sc = $ws.CreateShortcut('%USERPROFILE%\Desktop\InstaAPI Bot.lnk'); $sc.TargetPath = '%PYTHONW%'; $sc.Arguments = '\"%SCRIPT_DIR%tray.py\"'; $sc.WorkingDirectory = '%SCRIPT_DIR%'; $sc.Description = 'InstaAPI Comment DM Bot'; $sc.Save()"
echo      Desktop shortcut created!
echo.

echo [3/3] Adding to Windows Startup (auto-start on boot)...
powershell -Command ^
  "Set-ItemProperty -Path 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Run' -Name 'InstaAPI_DM_Bot' -Value ('\"%PYTHONW%\" \"%SCRIPT_DIR%tray.py\"')"
echo      Startup entry added!
echo.

echo  ================================================
echo    Installation Complete!
echo  ================================================
echo.
echo  >> Double-click "InstaAPI Bot" on Desktop to start
echo  >> Or it will auto-start next time you log in
echo  >> Look for the camera icon in system tray (bottom-right)
echo  >> Right-click tray icon to open dashboard
echo.
echo  Starting now...
echo.
start "" "%PYTHONW%" "%SCRIPT_DIR%tray.py"
timeout /t 3 /nobreak >nul
echo  InstaAPI is running in background!
echo  Check system tray (bottom-right corner).
echo.
pause
