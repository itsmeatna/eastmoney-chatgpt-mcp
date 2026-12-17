@echo off
cd /d "%~dp0"
where py >nul 2>&1
if not errorlevel 1 (
  py -3 -u "%~dp0local_outbound.py"
) else (
  python -u "%~dp0local_outbound.py"
)
if errorlevel 1 (
  echo.
  echo Startup failed. Please check the error above.
  pause
)
