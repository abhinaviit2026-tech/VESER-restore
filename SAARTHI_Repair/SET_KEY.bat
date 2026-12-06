@echo off
cd /d "%~dp0"
if not exist ".gemini-key" type nul > ".gemini-key"
echo Paste only your Gemini API key in Notepad, save with Ctrl+S, and close Notepad.
notepad.exe "%~dp0.gemini-key"
