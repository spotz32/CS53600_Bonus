[CmdletBinding()]
param(
    [string]$Python = "py",
    [switch]$SkipModelDownload
)

$ErrorActionPreference = "Stop"
$ProjectRoot = Split-Path -Parent $PSScriptRoot
$VenvPython = Join-Path $ProjectRoot ".venv\Scripts\python.exe"
$ModelDirectory = Join-Path $ProjectRoot "models"
$HandModel = Join-Path $ModelDirectory "hand_landmarker.task"
$HandModelUrl = "https://storage.googleapis.com/mediapipe-models/hand_landmarker/hand_landmarker/float16/1/hand_landmarker.task"
$ExpectedHandModelSha256 = "fbc2a30080c3c557093b5ddfc334698132eb341044ccee322ccf8bcf3607cde1"

if (-not (Test-Path -LiteralPath $VenvPython)) {
    & $Python -3.11 -m venv (Join-Path $ProjectRoot ".venv")
}
& $VenvPython -m pip install --upgrade pip
& $VenvPython -m pip install -r (Join-Path $ProjectRoot "requirements-lock.txt")
& $VenvPython -m pip install --no-deps -e "${ProjectRoot}[dev]"

New-Item -ItemType Directory -Force -Path $ModelDirectory | Out-Null
if (-not $SkipModelDownload -and -not (Test-Path -LiteralPath $HandModel)) {
    Invoke-WebRequest -Uri $HandModelUrl -OutFile $HandModel
}

Write-Host "Part B environment ready."
if (Test-Path -LiteralPath $HandModel) {
    $Hash = (Get-FileHash -Algorithm SHA256 -LiteralPath $HandModel).Hash.ToLowerInvariant()
    if ($Hash -ne $ExpectedHandModelSha256) {
        throw "Unexpected hand-landmarker SHA-256: $Hash"
    }
    Write-Host "Hand landmarker: $HandModel"
    Write-Host "SHA-256: $Hash"
} else {
    Write-Warning "Hand landmarker missing; rerun without -SkipModelDownload."
}

