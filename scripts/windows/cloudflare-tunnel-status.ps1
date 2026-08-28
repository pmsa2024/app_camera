param(
    [string]$Hostname = "camera.ruapc.uk",
    [string]$CloudflaredExe = ""
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

function Resolve-CloudflaredExe {
    param([string]$Explicit)

    if ($Explicit -and (Test-Path $Explicit)) {
        return (Resolve-Path $Explicit).Path
    }

    $cmd = Get-Command cloudflared -ErrorAction SilentlyContinue
    if ($cmd) {
        return $cmd.Source
    }

    $candidates = @(
        (Join-Path $PSScriptRoot "..\..\tools\cloudflared\cloudflared.exe"),
        "$env:ProgramFiles\cloudflared\cloudflared.exe",
        "$env:ProgramFiles(x86)\cloudflared\cloudflared.exe",
        "$env:LOCALAPPDATA\Microsoft\WinGet\Links\cloudflared.exe"
    )

    foreach ($candidate in $candidates) {
        if (Test-Path $candidate) {
            return (Resolve-Path $candidate).Path
        }
    }

    throw "cloudflared nao encontrado."
}

$cloudflared = Resolve-CloudflaredExe -Explicit $CloudflaredExe

Write-Host "=== Cloudflared Service ==="
sc.exe query cloudflared | Out-Host

Write-Host ""
Write-Host "=== Tunnels ==="
& $cloudflared tunnel list | Out-Host

Write-Host ""
Write-Host "=== Public Endpoint ==="
try {
    $resp = Invoke-WebRequest -Uri "https://$Hostname/status" -UseBasicParsing -TimeoutSec 8
    Write-Host "GET https://$Hostname/status -> $($resp.StatusCode)"
}
catch {
    Write-Host "Falha endpoint publico: $($_.Exception.Message)"
}
