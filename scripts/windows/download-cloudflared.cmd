@echo off
setlocal
powershell -ExecutionPolicy Bypass -File "%~dp0download-cloudflared.ps1" %*
endlocal
