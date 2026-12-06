@echo off
rem ====== Finger Scan launcher ======
rem Chrome ko popup-blocker OFF karke kholega, taaki gesture pe
rem YouTube + Gemini dono khud side-by-side khul jaayein.

setlocal
set "HERE=%~dp0"
set "PROFILE=%HERE%chrome-profile"
set "URL=file:///%HERE:\=/%index.html"

set "CHROME="
for %%P in (
  "%ProgramFiles%\Google\Chrome\Application\chrome.exe"
  "%ProgramFiles(x86)%\Google\Chrome\Application\chrome.exe"
  "%LocalAppData%\Google\Chrome\Application\chrome.exe"
) do if not defined CHROME if exist "%%~P" set "CHROME=%%~P"

if not defined CHROME (
  echo.
  echo   Google Chrome nahi mila. Pehle Chrome install karo.
  echo.
  pause
  exit /b 1
)

start "" "%CHROME%" --disable-popup-blocking --disable-features=PopupBlocking --user-data-dir="%PROFILE%" --new-window "%URL%"
endlocal
