param(
    [string]$ServiceName = "AppCameraBackend",
    [string]$ProjectRoot = "d:\app_camera"
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

$logsDir = Join-Path $ProjectRoot "logs"
$stdoutLog = Join-Path $logsDir "backend-service.out.log"
$stderrLog = Join-Path $logsDir "backend-service.err.log"

$service = Get-Service -Name $ServiceName -ErrorAction SilentlyContinue
if (-not $service) {
    Write-Host "Servico nao encontrado:" $ServiceName
    exit 1
}

Write-Host "Servico:" $service.Name
Write-Host "Estado:" $service.Status
Write-Host "Tipo arranque:" $service.StartType

if (Test-Path $stdoutLog) {
    Write-Host "Ultimas linhas STDOUT"
    Get-Content -Path $stdoutLog -Tail 20
}

if (Test-Path $stderrLog) {
    Write-Host "Ultimas linhas STDERR"
    Get-Content -Path $stderrLog -Tail 20
}
