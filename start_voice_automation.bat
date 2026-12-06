@echo off
setlocal EnableExtensions
title VESPER Voice Automation
cd /d "%~dp0"

rem The main VESER launcher owns the microphone, Gemini Live session and
rem VESPER OS bridge.  Do not start a second listener alongside it.
call "%~dp0launch.bat" %*
exit /b %errorlevel%
