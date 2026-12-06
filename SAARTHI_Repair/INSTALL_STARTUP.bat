@echo off
cd /d "%~dp0"
if exist ".venv\Scripts\python.exe" (
  ".venv\Scripts\python.exe" apply_startup.py
) else (
  where py >nul 2>nul
  if errorlevel 1 (python apply_startup.py) else (py -3 apply_startup.py)
)
pause
