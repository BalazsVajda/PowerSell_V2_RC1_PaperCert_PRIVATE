@echo off
setlocal
chcp 65001 >nul
cd /d "%~dp0"
powershell.exe -NoLogo -NoProfile -ExecutionPolicy Bypass -File "%~dp0START_ALL_12_BOTS_PAPER.ps1" %*
set "RC=%ERRORLEVEL%"
pause
exit /b %RC%
