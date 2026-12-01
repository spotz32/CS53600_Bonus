<#
.SYNOPSIS
  Installs everything Part C needs: its Python environment and the embedded Part A apps.

.DESCRIPTION
  1. Creates .venv with Python 3.11 and installs the evaluation harness (partc)
     with pandas, scikit-learn, matplotlib, seaborn, psutil, requests and pytest.
     The Part B feature code it evaluates is in .\partB\src (pure Python + NumPy).
  2. Checks the Android toolchain and builds the Part A apps in .\partA, which are
     the system under test.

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

Write-Host '== Part C Python environment ==' -ForegroundColor Cyan
& (Join-Path $PSScriptRoot 'scripts\Setup-PartC.ps1') -Python $Python
if ($LASTEXITCODE -and $LASTEXITCODE -ne 0) { throw "Python setup failed ($LASTEXITCODE)" }

if (-not $SkipAndroid) {
    Write-Host "`n== Embedded Part A Android apps ==" -ForegroundColor Cyan
    & (Join-Path $PSScriptRoot 'partA\Install-PartA.ps1')
    if ($LASTEXITCODE -and $LASTEXITCODE -ne 0) { throw "Android setup failed ($LASTEXITCODE)" }
}
Write-Host "`nPart C is installed. See README.md, section 'Run'." -ForegroundColor Green
