[CmdletBinding()]
param(
    [Parameter(Mandatory)][string]$PhoneIp,
    [string]$Capture = './data/capture 4 partD-v2',
    [string]$Previous = './data/capture 3 partD',
    [string]$PhoneSerial = '15311FDD4000DA',
    [string]$GlassesSerial = 'YM00DEC8P06388',
    [switch]$SkipInstall
)
# Essential check of the Part D v2 fixes (fast reconnect probing + resume at GOOD after a
# dead-link stall). 3 runs x 210 s, about 12 minutes, same fault schedule as capture 1/3:
#   r01-normal-01-none          -> 30 FPS must be preserved
#   r01-wifi-02-none, -05-none  -> 6 phone-only outages: recovery time and time back at HIGH
# Compared against Part A (capture 1) and the first Part D build (capture 3).
$ErrorActionPreference = 'Stop'
$repoRoot = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
Set-Location -LiteralPath $repoRoot

if (Test-Path -LiteralPath (Join-Path $repoRoot 'Bonus-PartC\session.lock')) {
    throw 'Another capture session is still running (Bonus-PartC\session.lock exists).'
}
if (-not $SkipInstall) {
    # Rebuilds and installs the v2 APKs on both devices and checks that frames flow.
    & (Join-Path $PSScriptRoot 'Start-PartD.ps1') -NoRecognition -NoBrowser `
        -GlassesSerial $GlassesSerial -PhoneSerial $PhoneSerial -PhoneIp $PhoneIp
}
& (Join-Path $PSScriptRoot 'Start-PartDReplay.ps1') -PhoneIp $PhoneIp -Capture $Capture `
    -PhoneSerial $PhoneSerial -GlassesSerial $GlassesSerial `
    -RunIds 'r01-normal-01-none', 'r01-wifi-02-none', 'r01-wifi-05-none' `
    -Label 'PartD-v2' -Previous $Previous -ExpectVariant 'v2-fast-resume'
