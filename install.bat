@echo off
setlocal EnableExtensions
pushd "%~dp0"
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\install-clean.ps1"
set "RESULT=%errorlevel%"
popd
if not "%RESULT%"=="0" if /i not "%~1"=="--no-pause" pause
exit /b %RESULT%
