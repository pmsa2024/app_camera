param(
    [string]$ServiceName = "AppCameraBackend",
    [string]$BindHost = "0.0.0.0",
    [int]$Port = 8000,
    [string]$ProjectRoot = "d:\app_camera",
    [string]$StreamInputProfile = "compatible",
    [string]$StreamFallbackInputProfile = "compatible",
    [int]$NoSegmentsProfileSwitchThreshold = 2,
    [string]$PythonExe = "",
    [string]$FfmpegExe = "",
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

    throw "NSSM nao encontrado. Instala com: winget install --id NSSM.NSSM -e"
}

function Resolve-PythonExe {
    param([string]$Explicit, [string]$Root)

    if ($Explicit -and (Test-Path $Explicit)) {
        return (Resolve-Path $Explicit).Path
    }

    $venv = Join-Path $Root ".venv\Scripts\python.exe"
    if (Test-Path $venv) {
        return (Resolve-Path $venv).Path
    }

    $known = "C:\Users\pmsa\AppData\Local\Programs\Python\Python312\python.exe"
    if (Test-Path $known) {
        return $known
    }

    $pythonCmd = Get-Command python -ErrorAction SilentlyContinue
    if ($pythonCmd) {
        return $pythonCmd.Source
    }

    throw "Python nao encontrado. Instala Python 3.12 ou define -PythonExe"
}

function Resolve-FfmpegExe {
    param([string]$Explicit)

    if ($Explicit -and (Test-Path $Explicit)) {
        return (Resolve-Path $Explicit).Path
    }

    $cmd = Get-Command ffmpeg -ErrorAction SilentlyContinue
    if ($cmd) {
        return $cmd.Source
    }

    $candidates = @(
        "$env:LOCALAPPDATA\Microsoft\WinGet\Packages\Gyan.FFmpeg_Microsoft.Winget.Source_8wekyb3d8bbwe\ffmpeg-8.1-full_build\bin\ffmpeg.exe",
        "$env:LOCALAPPDATA\Microsoft\WinGet\Links\ffmpeg.exe",
        "C:\ffmpeg\bin\ffmpeg.exe",
        "C:\Program Files\ffmpeg\bin\ffmpeg.exe"
    )

    foreach ($path in $candidates) {
        if (Test-Path $path) {
            return (Resolve-Path $path).Path
        }
    }

    throw "FFmpeg nao encontrado. Instala FFmpeg ou define -FfmpegExe"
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
        throw "Executa este script em PowerShell com privilegios de Administrador."
    }

    $argList = @(
        "-ExecutionPolicy", "Bypass",
        "-File", "`"$PSCommandPath`"",
        "-ServiceName", "`"$ServiceName`"",
        "-BindHost", "`"$BindHost`"",
        "-Port", "$Port",
        "-ProjectRoot", "`"$ProjectRoot`"",
        "-StreamInputProfile", "`"$StreamInputProfile`"",
        "-StreamFallbackInputProfile", "`"$StreamFallbackInputProfile`"",
        "-NoSegmentsProfileSwitchThreshold", "$NoSegmentsProfileSwitchThreshold",
        "-PythonExe", "`"$PythonExe`"",
        "-FfmpegExe", "`"$FfmpegExe`"",
        "-NssmExe", "`"$NssmExe`"",
        "-NoElevation"
    )

    Start-Process -FilePath "powershell" -ArgumentList $argList -Verb RunAs | Out-Null
    exit 0
}

function Stop-ConflictingPortProcess {
    param([int]$TargetPort)

    $listener = Get-NetTCPConnection -LocalPort $TargetPort -State Listen -ErrorAction SilentlyContinue | Select-Object -First 1
    if (-not $listener) {
        return
    }

    $pid = $listener.OwningProcess
    if (-not $pid) {
        return
    }

    try {
        $proc = Get-CimInstance Win32_Process -Filter "ProcessId = $pid"
        $cmdline = ($proc.CommandLine | Out-String).ToLowerInvariant()
        if ($cmdline -like "*uvicorn*backend.main:app*") {
            Stop-Process -Id $pid -Force -ErrorAction SilentlyContinue
            Start-Sleep -Milliseconds 700
        }
    }
    catch {
    }
}

Ensure-Admin -SkipElevation:$NoElevation
Stop-ConflictingPortProcess -TargetPort $Port

if (-not (Test-Path $ProjectRoot)) {
    throw "ProjectRoot invalido: $ProjectRoot"
}

$root = (Resolve-Path $ProjectRoot).Path
$nssm = Resolve-NssmExe -Explicit $NssmExe
$python = Resolve-PythonExe -Explicit $PythonExe -Root $root
$ffmpeg = Resolve-FfmpegExe -Explicit $FfmpegExe

$logsDir = Join-Path $root "logs"
New-Item -ItemType Directory -Path $logsDir -Force | Out-Null

$stdoutLog = Join-Path $logsDir "backend-service.out.log"
$stderrLog = Join-Path $logsDir "backend-service.err.log"

$arguments = "-m uvicorn backend.main:app --host $BindHost --port $Port"

& $nssm stop $ServiceName | Out-Null
& $nssm remove $ServiceName confirm | Out-Null

& $nssm install $ServiceName $python $arguments
& $nssm set $ServiceName AppDirectory $root
& $nssm set $ServiceName AppStdout $stdoutLog
& $nssm set $ServiceName AppStderr $stderrLog
& $nssm set $ServiceName AppRotateFiles 1
& $nssm set $ServiceName AppRotateOnline 1
& $nssm set $ServiceName AppRotateBytes 10485760
& $nssm set $ServiceName Start SERVICE_AUTO_START
& $nssm set $ServiceName AppExit Default Restart
& $nssm set $ServiceName AppThrottle 3000
& $nssm set $ServiceName AppEnvironmentExtra "FFMPEG_BINARY=$ffmpeg" "STREAM_INPUT_PROFILE=$StreamInputProfile" "STREAM_FALLBACK_INPUT_PROFILE=$StreamFallbackInputProfile" "STREAM_NO_SEGMENTS_PROFILE_SWITCH_THRESHOLD=$NoSegmentsProfileSwitchThreshold" "AUTO_START_RECORDING=true" "RECORDINGS_MAX_GB=16"

sc.exe failure $ServiceName reset= 86400 actions= restart/5000/restart/10000/restart/30000 | Out-Null

& $nssm start $ServiceName

Write-Host "Servico instalado e iniciado:" $ServiceName
Write-Host "Python:" $python
Write-Host "FFmpeg:" $ffmpeg
Write-Host "NSSM:" $nssm
Write-Host "Logs:" $logsDir
