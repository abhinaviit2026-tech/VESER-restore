@echo off
cd /d "%~dp0"
if exist ".venv\Scripts\python.exe" (
  .venv\Scripts\python.exe patch_ui.py
) else (
  where py >nul 2>nul
  if errorlevel 1 (python patch_ui.py) else (py -3 patch_ui.py)
)
pause
