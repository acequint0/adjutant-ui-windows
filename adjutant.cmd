@echo off
setlocal EnableExtensions
set "ADJUTANT_UI_ROOT=%~dp0"
if "%ADJUTANT_UI_ROOT:~-1%"=="\" set "ADJUTANT_UI_ROOT=%ADJUTANT_UI_ROOT:~0,-1%"

where python >nul 2>&1
if errorlevel 1 (
  echo adjutant: python is required and was not found on PATH.
  echo Install Python 3 from https://www.python.org/ or `winget install Python.Python.3.13`
  exit /b 127
)

python "%ADJUTANT_UI_ROOT%\server.py" %*
exit /b %ERRORLEVEL%
