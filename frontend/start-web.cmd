@echo off
cd /d "%~dp0"
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0start-web.ps1" -OpenBrowser
if errorlevel 1 echo Startup failed. See the message above.
pause
