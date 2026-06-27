@echo off
setlocal
chcp 65001 >nul
set "BOTDIR=%~dp0"
for %%I in ("%BOTDIR%\..\..") do set "PROJECTROOT=%%~fI"
set "PYTHON=%PROJECTROOT%\.venv\Scripts\python.exe"
set "BOTMAIN=%BOTDIR%main.py"
if not exist "%PYTHON%" (
  echo MISSING_PYTHON_RUNTIME: %PYTHON%
  pause
  exit /b 1
)
cd /d "%PROJECTROOT%"
if "%~1"=="" (
  "%PYTHON%" "%BOTMAIN%" --mode paper --loop --interval-seconds 60
) else (
  "%PYTHON%" "%BOTMAIN%" %*
)
set "RC=%ERRORLEVEL%"
if not "%RC%"=="0" pause
exit /b %RC%
