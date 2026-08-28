param(
    [string]$ServiceName = "AppCameraBackend",
    [string]$NssmExe = "",
    [switch]$NoElevation
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

function Resolve-NssmExe {
    param([string]$Explicit)

    if ($Explicit -and (Test-Path $Explicit)) {
        return (Resolve-Path $Explicit).Path
    }

    $cmd = Get-Command nssm -ErrorAction SilentlyContinue
    if ($cmd) {
        return $cmd.Source
    }

    $candidates = @(
        "$env:LOCALAPPDATA\Microsoft\WinGet\Links\nssm.exe",
        "$env:LOCALAPPDATA\Microsoft\WinGet\Packages\NSSM.NSSM_Microsoft.Winget.Source_8wekyb3d8bbwe\nssm-2.24-101-g897c7ad\win64\nssm.exe",
        "$env:LOCALAPPDATA\Microsoft\WinGet\Packages\NSSM.NSSM_Microsoft.Winget.Source_8wekyb3d8bbwe\nssm-2.24-101-g897c7ad\win32\nssm.exe"
    )

    foreach ($path in $candidates) {
        if (Test-Path $path) {
            return (Resolve-Path $path).Path
        }
    }

    throw "NSSM nao encontrado."
}

function Ensure-Admin {
    param([switch]$SkipElevation)

    $isAdmin = ([Security.Principal.WindowsPrincipal] [Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole(
        [Security.Principal.WindowsBuiltInRole]::Administrator
    )
    if ($isAdmin) {
        return
    }

    if ($SkipElevation) {
        throw "Executa em PowerShell como Administrador."
    }

    $argList = @(
        "-ExecutionPolicy", "Bypass",
        "-File", "`"$PSCommandPath`"",
        "-ServiceName", "`"$ServiceName`"",
        "-NssmExe", "`"$NssmExe`"",
        "-NoElevation"
    )

    Start-Process -FilePath "powershell" -ArgumentList $argList -Verb RunAs | Out-Null
    exit 0
}

Ensure-Admin -SkipElevation:$NoElevation

$nssm = Resolve-NssmExe -Explicit $NssmExe

& $nssm stop $ServiceName | Out-Null
& $nssm remove $ServiceName confirm

Write-Host "Servico removido:" $ServiceName
