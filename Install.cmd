@echo off
setlocal DisableDelayedExpansion
if "%~1"=="" (
  powershell.exe -NoLogo -NoProfile -STA -ExecutionPolicy Bypass -File "%~dp0bootstrap.ps1"
) else (
  powershell.exe -NoLogo -NoProfile -STA -ExecutionPolicy Bypass -File "%~dp0bootstrap.ps1" -Launcher "%~1"
)
set "patcher_exit=%errorlevel%"
if not "%patcher_exit%"=="0" pause
exit /b %patcher_exit%
