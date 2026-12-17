@echo off
cd /d "%~dp0"
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0start_local_relay.ps1"
if errorlevel 1 (
  echo.
  echo Startup failed. Please review the error above.
  pause
)
