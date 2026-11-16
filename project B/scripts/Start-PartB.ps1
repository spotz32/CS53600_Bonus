[CmdletBinding()]
param(
    [Parameter(Mandatory = $true)][string]$PhoneIp,
    [int]$RelayPort = 8081,
    [int]$DashboardPort = 8000,
    [double]$RecognitionFps = 6.0,
    [double]$ConfidenceThreshold = 0.55,
    [int]$SmoothingMs = 500
)

$ErrorActionPreference = "Stop"
$ProjectRoot = Split-Path -Parent $PSScriptRoot
$VenvPython = Join-Path $ProjectRoot ".venv\Scripts\python.exe"
if (-not (Test-Path -LiteralPath $VenvPython)) {
    throw "Part B environment is missing. Run '& `"$PSScriptRoot\Setup-PartB.ps1`"' first."
}

& $VenvPython -m gesture_app.cli `
    --phone-ip $PhoneIp `
    --relay-port $RelayPort `
    --port $DashboardPort `
    --recognition-fps $RecognitionFps `
    --confidence-threshold $ConfidenceThreshold `
    --smoothing-ms $SmoothingMs

