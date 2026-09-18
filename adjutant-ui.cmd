@echo off
setlocal EnableExtensions
rem Hotkey / Start Menu launcher: reuse a live console if one is up.
set "ADJUTANT_UI_ROOT=%~dp0"
if "%ADJUTANT_UI_ROOT:~-1%"=="\" set "ADJUTANT_UI_ROOT=%ADJUTANT_UI_ROOT:~0,-1%"
python "%ADJUTANT_UI_ROOT%\server.py" --status 2>nul | findstr /b /c:"online" >nul
if not errorlevel 1 (
  python "%ADJUTANT_UI_ROOT%\server.py" --web %*
  exit /b %ERRORLEVEL%
)
python "%ADJUTANT_UI_ROOT%\server.py" --web %*
exit /b %ERRORLEVEL%
