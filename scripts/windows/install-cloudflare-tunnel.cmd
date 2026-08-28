@echo off
setlocal
powershell -ExecutionPolicy Bypass -File "%~dp0install-cloudflare-tunnel.ps1" %*
endlocal
