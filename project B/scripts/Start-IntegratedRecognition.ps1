[CmdletBinding()]
param(
    [Parameter(Mandatory)][string]$PhoneIp,
    [int]$RelayPort = 8081,
    [int]$DashboardPort = 8000
)
$ErrorActionPreference = 'Stop'
$projectRoot = Split-Path -Parent $PSScriptRoot
$python = Join-Path $projectRoot '.venv\Scripts\python.exe'
foreach ($required in @($python, (Join-Path $projectRoot 'models\gesture_classifier.joblib'), (Join-Path $projectRoot 'models\hand_landmarker.task'))) {
    if (-not (Test-Path -LiteralPath $required)) { throw "Recognition prerequisite missing: $required" }
}
$statusUrl = "http://127.0.0.1:$DashboardPort/api/status"
$phoneUrl = "http://${PhoneIp}:$RelayPort"
$existing = $null
try { $existing = Invoke-RestMethod -Uri $statusUrl -TimeoutSec 2 } catch { }
if ($existing.phone_control_url -eq $phoneUrl -and $existing.settings.stream_url -eq "$phoneUrl/stream") {
    Write-Host "Recognition service ready: http://127.0.0.1:$DashboardPort" -ForegroundColor Green
    return
}
$listeners = @(Get-NetTCPConnection -State Listen -LocalPort $DashboardPort -ErrorAction SilentlyContinue)
foreach ($ownerId in @($listeners.OwningProcess | Select-Object -Unique)) {
    $ownerProcess = Get-CimInstance Win32_Process -Filter "ProcessId = $ownerId"
    # Windows venv python.exe launches the base interpreter as a child.
    $parentProcess = Get-CimInstance Win32_Process -Filter "ProcessId = $($ownerProcess.ParentProcessId)"
    $projectPython = $ownerProcess.ExecutablePath -eq $python -or (
        $parentProcess.ExecutablePath -eq $python -and $parentProcess.CommandLine -match '-m\s+gesture_app\.cli\b')
    if (-not $projectPython -or $ownerProcess.CommandLine -notmatch '-m\s+gesture_app\.cli\b') {
        throw "Port $DashboardPort is used by another application. Choose -DashboardPort."
    }
    Write-Host 'Restarting this project''s recognition service with phone controls.'
    Stop-Process -Id $ownerId
    Wait-Process -Id $ownerId -Timeout 10 -ErrorAction SilentlyContinue
}
$logDirectory = Join-Path $env:TEMP 'cs536-recognition'
New-Item -ItemType Directory -Path $logDirectory -Force | Out-Null
$logId = Get-Date -Format 'yyyyMMdd-HHmmss-fff'
$outputLog = Join-Path $logDirectory "$logId-output.log"
$errorLog = Join-Path $logDirectory "$logId-error.log"
$process = Start-Process -FilePath $python -ArgumentList @('-m', 'gesture_app.cli', '--phone-ip', $PhoneIp,
    '--relay-port', "$RelayPort", '--port', "$DashboardPort", '--phone-control') `
    -WorkingDirectory $projectRoot -WindowStyle Hidden -RedirectStandardOutput $outputLog `
    -RedirectStandardError $errorLog -PassThru
$deadline = (Get-Date).AddSeconds(30)
do {
    $process.Refresh()
    if ($process.HasExited) { throw "Recognition service exited. See $errorLog" }
    try {
        $status = Invoke-RestMethod -Uri $statusUrl -TimeoutSec 2
        if ($status.phone_control_url -eq $phoneUrl) {
            Write-Host "Recognition service ready: http://127.0.0.1:$DashboardPort" -ForegroundColor Green
            return
        }
    } catch { }
    Start-Sleep -Milliseconds 500
} while ((Get-Date) -lt $deadline)
throw "Recognition startup timed out. See $errorLog"
