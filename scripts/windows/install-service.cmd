@echo off
setlocal
powershell -ExecutionPolicy Bypass -File "%~dp0install-service.ps1" %*
endlocal
