@echo off
cd /d "%~dp0.."
".automation\browser-use-env\Scripts\python.exe" -m vesper_os.communications.instagram_browser login
pause
