param(
    [string]$OutputPath = "d:\app_camera\tools\cloudflared\cloudflared.exe"
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

$targetDir = Split-Path -Parent $OutputPath
New-Item -ItemType Directory -Path $targetDir -Force | Out-Null

$url = "https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-windows-amd64.exe"

Write-Host "A descarregar cloudflared de $url"
Invoke-WebRequest -Uri $url -OutFile $OutputPath -UseBasicParsing

if (-not (Test-Path $OutputPath)) {
    throw "Download falhou: $OutputPath"
}

$size = (Get-Item $OutputPath).Length
Write-Host "Download concluido: $OutputPath ($size bytes)"
