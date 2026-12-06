@echo off
title InstaAPI - Comment to DM Automation
color 0A
echo.
echo  ============================================
echo    InstaAPI - Comment to DM Bot
echo    Official Instagram Graph API
echo  ============================================
echo.
echo  Frontend: http://localhost:8000
echo  API Docs: http://localhost:8000/docs
echo  Webhook:  http://localhost:8000/webhook
echo.
echo  Press Ctrl+C to stop.
echo  ============================================
echo.
cd /d "%~dp0backend"
python -m uvicorn main:app --host 0.0.0.0 --port 8000 --reload
pause
