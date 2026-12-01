<#
.SYNOPSIS
  Installs everything Part D needs: the comparison environment, the baseline Part A
  apps, and the enhanced Part D apps.

.DESCRIPTION
  1. Creates partC\.venv with Python 3.11 and installs the embedded Part C harness
     (.\partC) used to run and analyze matched Part A vs Part D captures.
  2. Checks the Android toolchain and builds the baseline apps in .\partA.
  3. Builds the enhanced Part D apps in this folder.

  Requirements: Windows 10/11, Python 3.11 (64-bit, "py -3.11" must work), internet
  access, Android Studio (bundled JDK), Android SDK Platform 37, Build-Tools and
  Platform-Tools (adb).
#>
[CmdletBinding()]
param(
    [string]$Python = 'py',
    [switch]$SkipAndroid
)
$ErrorActionPreference = 'Stop'
$root = $PSScriptRoot
$venvPython = Join-Path $root 'partC\.venv\Scripts\python.exe'

Write-Host '== Part D Python environment (embedded Part C harness) ==' -ForegroundColor Cyan
if (-not (Test-Path -LiteralPath $venvPython)) {
    & $Python -3.11 -m venv (Join-Path $root 'partC\.venv')
    if ($LASTEXITCODE -ne 0) { throw 'Could not create partC\.venv. Install Python 3.11 (64-bit).' }
}
& $venvPython -m pip install --upgrade pip
& $venvPython -m pip install -e (Join-Path $root 'partC')
if ($LASTEXITCODE -ne 0) { throw 'pip install failed' }
& $venvPython -m pip check

if (-not $SkipAndroid) {
    Write-Host "`n== Baseline Part A apps (.\partA) ==" -ForegroundColor Cyan
    & (Join-Path $root 'partA\Install-PartA.ps1')
    if ($LASTEXITCODE -and $LASTEXITCODE -ne 0) { throw "Part A setup failed ($LASTEXITCODE)" }

    Write-Host "`n== Enhanced Part D apps ==" -ForegroundColor Cyan
    $env:JAVA_HOME = 'C:\Program Files\Android\Android Studio\jbr'
    $env:ANDROID_HOME = Join-Path $env:LOCALAPPDATA 'Android\Sdk'
    $env:ANDROID_SDK_ROOT = $env:ANDROID_HOME
    Push-Location $root
    try {
        & '.\gradlew.bat' assembleDebug
        if ($LASTEXITCODE -ne 0) { throw "Part D Gradle build failed ($LASTEXITCODE)" }
    } finally { Pop-Location }
}
Write-Host "`nPart D is installed. See README.md, section 'Run'." -ForegroundColor Green
