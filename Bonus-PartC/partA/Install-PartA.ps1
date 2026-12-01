<#
.SYNOPSIS
  Checks the Android toolchain for Part A and builds both apps once.

.DESCRIPTION
  Part A is two Android apps (glass-sender for the INMO Air 2 glasses and
  phone-receiver for the Android phone) built with the Gradle wrapper in this folder.
  This script verifies every prerequisite, prints exactly what is missing, and then
  runs a debug build so the first launch does not fail halfway.

  Requirements (Windows 10/11):
    - Android Studio (its bundled JDK "jbr" is used; JDK 17 or newer)
    - Android SDK Platform 37 and Android SDK Build-Tools (install both with
      Android Studio > Tools > SDK Manager)
    - Android SDK Platform-Tools (adb)
    - Internet access on the first build (Gradle 9.6.0 and Android Gradle Plugin
      9.4.0 are downloaded automatically by the wrapper)

.PARAMETER SkipBuild
  Only check prerequisites; do not run Gradle.
#>
[CmdletBinding()]
param([switch]$SkipBuild)

$ErrorActionPreference = 'Stop'
$projectRoot = $PSScriptRoot
$studioJdk = 'C:\Program Files\Android\Android Studio\jbr'
$androidSdk = Join-Path $env:LOCALAPPDATA 'Android\Sdk'
$problems = @()

function Write-Check([string]$Name, [bool]$Ok, [string]$Fix) {
    if ($Ok) { Write-Host "  [ok]      $Name" -ForegroundColor Green }
    else { Write-Host "  [missing] $Name" -ForegroundColor Red; $script:problems += "$Name -> $Fix" }
}

Write-Host "Checking Android prerequisites for $projectRoot" -ForegroundColor Cyan
Write-Check 'Android Studio JDK (jbr)' (Test-Path (Join-Path $studioJdk 'bin\java.exe')) `
    'Install Android Studio to C:\Program Files\Android\Android Studio (https://developer.android.com/studio)'
Write-Check "Android SDK folder ($androidSdk)" (Test-Path $androidSdk) `
    'Open Android Studio once and finish the setup wizard (it installs the SDK here)'
Write-Check 'Android SDK Platform-Tools (adb)' (Test-Path (Join-Path $androidSdk 'platform-tools\adb.exe')) `
    'Android Studio > Tools > SDK Manager > SDK Tools > Android SDK Platform-Tools'
$platform = Get-ChildItem (Join-Path $androidSdk 'platforms') -Directory -ErrorAction SilentlyContinue |
    Where-Object Name -match '^android-37'
Write-Check 'Android SDK Platform 37' ([bool]$platform) `
    'Android Studio > Tools > SDK Manager > SDK Platforms > Android API 37'
$buildTools = Get-ChildItem (Join-Path $androidSdk 'build-tools') -Directory -ErrorAction SilentlyContinue
Write-Check 'Android SDK Build-Tools' ([bool]$buildTools) `
    'Android Studio > Tools > SDK Manager > SDK Tools > Android SDK Build-Tools'

if ($problems) {
    Write-Host "`nInstall the missing items, then rerun this script:" -ForegroundColor Yellow
    $problems | ForEach-Object { Write-Host "  - $_" }
    exit 1
}

if (-not $SkipBuild) {
    Write-Host "`nBuilding both apps (first run downloads Gradle; this can take several minutes)..." -ForegroundColor Cyan
    $env:JAVA_HOME = $studioJdk
    $env:ANDROID_HOME = $androidSdk
    $env:ANDROID_SDK_ROOT = $androidSdk
    Push-Location $projectRoot
    try {
        & '.\gradlew.bat' assembleDebug
        if ($LASTEXITCODE -ne 0) { throw "Gradle build failed with exit code $LASTEXITCODE" }
    } finally { Pop-Location }
    $asset = Join-Path $projectRoot 'phone-receiver\src\main\assets\gesture_forest.bin'
    if (-not (Test-Path $asset)) {
        Write-Warning "The trained gesture model ($asset) is missing; recognition will report a model error."
    }
}
Write-Host "`nPart A is installed. Next: plug in both devices and run .\scripts\Start-PartA.ps1" -ForegroundColor Green
