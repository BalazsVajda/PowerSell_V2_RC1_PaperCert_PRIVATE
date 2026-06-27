@echo off
setlocal
chcp 65001 >nul
cd /d "%~dp0"
powershell.exe -NoLogo -NoProfile -ExecutionPolicy Bypass -File "%~dp0SMOKE_TEST_ALL_12_BOTS.ps1" %*
set "RC=%ERRORLEVEL%"
pause
exit /b %RC%
