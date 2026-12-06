@echo off
echo.
echo  ==============================================
echo   JARVIS Remote Server  ^|  Hedremo Corporation
echo  ==============================================
echo.

REM Install dependencies if needed
pip install flask flask-socketio python-socketio eventlet --quiet

echo  Starting server on port 5000...
echo  Your Android app should connect to:
echo.
for /f "tokens=2 delims=:" %%a in ('ipconfig ^| findstr /r "IPv4.*192\.168\."') do (
    set IP=%%a
    set IP=!IP: =!
    echo    WiFi:   http://!IP!:5000
)
echo    Remote: Run ngrok separately: ngrok http 5000
echo.

python jarvis_server.py
pause