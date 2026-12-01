<#
.SYNOPSIS
  Installs everything Part B needs: its Python environment and the embedded Part A apps.

.DESCRIPTION
  1. Creates .venv with Python 3.11 and installs the pinned packages
     (MediaPipe, scikit-learn, OpenCV, FastAPI, ...) from requirements-lock.txt.
  2. Downloads Google's MediaPipe hand_landmarker.task model and verifies its SHA-256.
  3. Checks the Android toolchain and builds the Part A apps in .\partA, which carry
     the trained gesture model to the phone.

  Requirements: Windows 10/11, Python 3.11 (64-bit, "py -3.11" must work), internet
  access, plus the Android requirements listed in partA\Install-PartA.ps1
  (Android Studio, SDK Platform 37, Build-Tools, Platform-Tools/adb).
#>
[CmdletBinding()]
param(
    [string]$Python = 'py',
    [switch]$SkipAndroid
)
$ErrorActionPreference = 'Stop'

Write-Host '== Part B Python environment ==' -ForegroundColor Cyan
& (Join-Path $PSScriptRoot 'scripts\Setup-PartB.ps1') -Python $Python
if ($LASTEXITCODE -and $LASTEXITCODE -ne 0) { throw "Python setup failed ($LASTEXITCODE)" }

if (-not $SkipAndroid) {
    Write-Host "`n== Embedded Part A Android apps ==" -ForegroundColor Cyan
    & (Join-Path $PSScriptRoot 'partA\Install-PartA.ps1')
    if ($LASTEXITCODE -and $LASTEXITCODE -ne 0) { throw "Android setup failed ($LASTEXITCODE)" }
}
Write-Host "`nPart B is installed. See README.md, section 'Run'." -ForegroundColor Green
