@echo off
rem Double-click launcher (Step 10b): builds the frontend if needed, then runs the backend. Options: see run_offline.ps1
rem Examples:  run_offline.bat   |   run_offline.bat -Port 9000   |   run_offline.bat -Lan   |   run_offline.bat -ForceBuild
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0run_offline.ps1" %*
set RC=%ERRORLEVEL%
if not "%RC%"=="0" (
  echo.
  echo Launcher stopped ^(exit code %RC%^).
  pause
)
exit /b %RC%
