[CmdletBinding()]
param(
    [switch]$SkipLint
)

$ErrorActionPreference = 'Stop'
$partAProjectRoot = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
$partAStudioJdk = 'C:\Program Files\Android\Android Studio\jbr'
$partAAndroidSdk = Join-Path $env:LOCALAPPDATA 'Android\Sdk'

if (-not (Test-Path -LiteralPath (Join-Path $partAStudioJdk 'bin\java.exe'))) {
    throw "Android Studio JDK not found at $partAStudioJdk"
}
if (-not (Test-Path -LiteralPath $partAAndroidSdk)) {
    throw "Android SDK not found at $partAAndroidSdk"
}

$env:JAVA_HOME = $partAStudioJdk
$env:ANDROID_HOME = $partAAndroidSdk
$env:ANDROID_SDK_ROOT = $partAAndroidSdk

$partATasks = @('clean', 'assembleDebug')
if (-not $SkipLint) {
    $partATasks += 'lint'
}

Push-Location $partAProjectRoot
try {
    & '.\gradlew.bat' @partATasks
    if ($LASTEXITCODE -ne 0) {
        throw "Gradle failed with exit code $LASTEXITCODE"
    }
} finally {
    Pop-Location
}

Write-Host 'Build succeeded.' -ForegroundColor Green
Write-Host (Join-Path $partAProjectRoot 'glass-sender\build\outputs\apk\debug\glass-sender-debug.apk')
Write-Host (Join-Path $partAProjectRoot 'phone-receiver\build\outputs\apk\debug\phone-receiver-debug.apk')

