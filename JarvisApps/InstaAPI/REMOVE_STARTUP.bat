@echo off
title InstaAPI - Remove from Startup
color 0C
echo.
echo  Removing InstaAPI from Windows Startup...
powershell -Command "Remove-ItemProperty -Path 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Run' -Name 'InstaAPI_DM_Bot' -ErrorAction SilentlyContinue"
echo  Done! InstaAPI will not auto-start anymore.
echo.
echo  To start manually: double-click START_TRAY.bat
pause
