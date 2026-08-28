param(
    [string]$TunnelName = "app-camera",
    [string]$Hostname = "camera.ruapc.uk",
    [string]$OriginUrl = "http://127.0.0.1:8000",
    [string]$TunnelToken = "",
    [string]$CloudflaredExe = "",
    [string]$ConfigDir = "",
    [switch]$NoElevation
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
        "$env:LOCALAPPDATA\Microsoft\WinGet\Links\cloudflared.exe",
        "$env:LOCALAPPDATA\Microsoft\WinGet\Packages\Cloudflare.cloudflared*\cloudflared.exe"
    )

    foreach ($candidate in $candidates) {
        $resolved = Get-ChildItem -Path $candidate -ErrorAction SilentlyContinue | Select-Object -First 1
        if ($resolved -and (Test-Path $resolved.FullName)) {
            return $resolved.FullName
        }
    }

    throw "cloudflared nao encontrado. Instala primeiro: https://developers.cloudflare.com/cloudflare-one/connections/connect-networks/downloads/"
}

function Ensure-Admin {
    param(
        [switch]$SkipElevation,
        [string]$TunnelNameArg,
        [string]$HostnameArg,
        [string]$OriginUrlArg,
        [string]$TunnelTokenArg,
        [string]$CloudflaredExeArg,
        [string]$ConfigDirArg
    )

    $isAdmin = ([Security.Principal.WindowsPrincipal] [Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole(
        [Security.Principal.WindowsBuiltInRole]::Administrator
    )

    if ($isAdmin) {
        return
    }

    if ($SkipElevation) {
        throw "Executa este script em PowerShell com privilegios de Administrador."
    }

    $argList = @(
        "-ExecutionPolicy", "Bypass",
        "-File", "`"$PSCommandPath`"",
        "-TunnelName", "`"$TunnelNameArg`"",
        "-Hostname", "`"$HostnameArg`"",
        "-OriginUrl", "`"$OriginUrlArg`"",
        "-TunnelToken", "`"$TunnelTokenArg`"",
        "-CloudflaredExe", "`"$CloudflaredExeArg`"",
        "-ConfigDir", "`"$ConfigDirArg`"",
        "-NoElevation"
    )

    Start-Process -FilePath "powershell" -ArgumentList $argList -Verb RunAs | Out-Null
    exit 0
}

function Get-TunnelIdFromInfo {
    param(
        [string]$Cloudflared,
        [string]$Name
    )

    $output = (& $Cloudflared tunnel info $Name 2>&1 | Out-String)
    $match = [regex]::Match($output, "([0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[1-5][0-9a-fA-F]{3}-[89abAB][0-9a-fA-F]{3}-[0-9a-fA-F]{12})")
    if ($match.Success) {
        return $match.Groups[1].Value
    }

    return ""
}

function Ensure-TunnelExists {
    param(
        [string]$Cloudflared,
        [string]$Name
    )

    $list = (& $Cloudflared tunnel list 2>&1 | Out-String)
    if ($list -match [regex]::Escape($Name)) {
        return
    }

    Write-Host "A criar tunnel '$Name'..."
    & $Cloudflared tunnel create $Name | Out-Host
}

function Resolve-CredentialsFile {
    param(
        [string]$Cloudflared,
        [string]$Name,
        [string]$CfgDir
    )

    $tunnelId = Get-TunnelIdFromInfo -Cloudflared $Cloudflared -Name $Name
    if ($tunnelId) {
        $candidate = Join-Path $CfgDir "$tunnelId.json"
        if (Test-Path $candidate) {
            return $candidate
        }
    }

    $jsonFiles = Get-ChildItem -Path $CfgDir -Filter "*.json" -ErrorAction SilentlyContinue | Sort-Object LastWriteTime -Descending
    if ($jsonFiles.Count -eq 1) {
        return $jsonFiles[0].FullName
    }

    foreach ($file in $jsonFiles) {
        try {
            $content = Get-Content -Path $file.FullName -Raw
            if ($tunnelId -and $content -match [regex]::Escape($tunnelId)) {
                return $file.FullName
            }
        }
        catch {
        }
    }

    throw "Nao foi possivel resolver o ficheiro de credenciais do tunnel em $CfgDir"
}

if (-not $ConfigDir) {
    $ConfigDir = Join-Path $env:USERPROFILE ".cloudflared"
}

$cloudflared = Resolve-CloudflaredExe -Explicit $CloudflaredExe
New-Item -ItemType Directory -Path $ConfigDir -Force | Out-Null

if ($TunnelToken) {
    Ensure-Admin -SkipElevation:$NoElevation -TunnelNameArg $TunnelName -HostnameArg $Hostname -OriginUrlArg $OriginUrl -TunnelTokenArg $TunnelToken -CloudflaredExeArg $cloudflared -ConfigDirArg $ConfigDir

    Write-Host "A instalar servico cloudflared via Tunnel Token..."
    & $cloudflared service uninstall | Out-Null
    & $cloudflared service install $TunnelToken | Out-Host

    Start-Sleep -Seconds 1
    sc.exe start cloudflared | Out-Null

    Write-Host "Tunnel configurado com sucesso (modo token)"
    Write-Host "Hostname publico esperado: https://$Hostname"
    Write-Host "Origem local esperada no dashboard: $OriginUrl"
    Write-Host "Teste rapido: https://$Hostname/status"
    exit 0
}

$certPath = Join-Path $ConfigDir "cert.pem"
if (-not (Test-Path $certPath)) {
    Write-Host "Autenticacao Cloudflare necessaria. Vai abrir o browser para login..."
    & $cloudflared tunnel login | Out-Host

    if (-not (Test-Path $certPath)) {
        throw "Login Cloudflare incompleto: cert.pem nao encontrado em $ConfigDir"
    }
}

Ensure-TunnelExists -Cloudflared $cloudflared -Name $TunnelName

Write-Host "A criar/atualizar DNS route para $Hostname..."
& $cloudflared tunnel route dns $TunnelName $Hostname | Out-Host

$credentialsFile = Resolve-CredentialsFile -Cloudflared $cloudflared -Name $TunnelName -CfgDir $ConfigDir
$tunnelId = [System.IO.Path]::GetFileNameWithoutExtension($credentialsFile)

$configPath = Join-Path $ConfigDir "config.yml"
$configContent = @"
tunnel: $tunnelId
credentials-file: $credentialsFile

ingress:
  - hostname: $Hostname
    service: $OriginUrl
  - service: http_status:404
"@

Set-Content -Path $configPath -Value $configContent -Encoding ascii

Ensure-Admin -SkipElevation:$NoElevation -TunnelNameArg $TunnelName -HostnameArg $Hostname -OriginUrlArg $OriginUrl -TunnelTokenArg $TunnelToken -CloudflaredExeArg $cloudflared -ConfigDirArg $ConfigDir

Write-Host "A instalar servico cloudflared..."
& $cloudflared service uninstall | Out-Null
& $cloudflared service install | Out-Host

Start-Sleep -Seconds 1
sc.exe start cloudflared | Out-Null

Write-Host "Tunnel configurado com sucesso"
Write-Host "Hostname publico: https://$Hostname"
Write-Host "Origem local: $OriginUrl"
Write-Host "Config: $configPath"
Write-Host "Teste rapido: https://$Hostname/status"
