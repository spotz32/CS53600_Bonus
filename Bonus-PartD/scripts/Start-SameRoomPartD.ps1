[CmdletBinding()]
param(
    [string]$PhoneIp = '192.168.137.154',
    [string]$PhoneSerial = '15311FDD4000DA',
    [string]$GlassesSerial = 'YM00DEC8P06388',
    [string]$Capture = './data/capture 4 partD-v2',
    [string]$Baseline = './data/capture 1',
    # Minutes to wait for the glasses to appear on USB before giving up.
    [int]$WaitMinutes = 120,
    [switch]$NoPowerOff
)
# Same-room Part D v2: completes the 13-run list (10 normal + 3 phone outages) in capture 4,
# matching capture 1 (Part A, same room/hotspot). Already completed runs are skipped.
# Glasses stay on USB. When everything finishes (or fails), the glasses are powered off.
$ErrorActionPreference = 'Stop'
$repoRoot = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
Set-Location -LiteralPath $repoRoot
$runIds = @(1..10 | ForEach-Object { 'r01-normal-{0:D2}-none' -f $_ }) +
          @('r01-wifi-02-none', 'r01-wifi-05-none', 'r01-wifi-08-none')

function Get-AdbState([string]$Serial) {
    $line = (& adb devices) | Where-Object { $_ -match "^$([regex]::Escape($Serial))\s+(\S+)" } | Select-Object -First 1
    if ($line -match '\s(\S+)$') { return $Matches[1] }
    return $null
}

if (Test-Path -LiteralPath (Join-Path $repoRoot 'Bonus-PartC\session.lock')) {
    throw 'Another capture session is running (Bonus-PartC\session.lock exists).'
}
if ((Get-AdbState $PhoneSerial) -ne 'device') { throw "Phone $PhoneSerial is not connected over USB." }

function Get-GlassesHotspotIp([string]$Serial) {
    # Tolerates the glasses booting, Wi-Fi not up yet, or USB briefly dropping.
    if ((Get-AdbState $Serial) -ne 'device') { return $null }
    $out = (cmd /c "adb -s $Serial shell ip -4 addr show wlan0 2>&1") -join ' '
    if ($out -match 'inet (192\.168\.137\.\d+)') { return $Matches[1] }
    return $null
}

Write-Host "Waiting for glasses $GlassesSerial on USB and on the laptop hotspot (turn them on and plug them in)..." -ForegroundColor Cyan
$deadline = (Get-Date).AddMinutes($WaitMinutes)
$stableSince = $null
while ($true) {
    if ((Get-Date) -gt $deadline) { throw "Glasses were not ready on USB + hotspot within $WaitMinutes minutes." }
    $ip = Get-GlassesHotspotIp $GlassesSerial
    if ($ip) {
        if (-not $stableSince) { $stableSince = Get-Date; Write-Host "Glasses at $ip; checking the connection stays up..." }
        elseif (((Get-Date) - $stableSince).TotalSeconds -ge 30) { break }
    } elseif ($stableSince) {
        Write-Host 'Glasses dropped off; waiting again...' -ForegroundColor Yellow
        $stableSince = $null
    }
    Start-Sleep -Seconds 5
}
Write-Host "Glasses ready (USB + hotspot $ip) at $(Get-Date -Format s)." -ForegroundColor Green

try {
    Write-Host "`n=== Part D v2: build and install ===" -ForegroundColor Cyan
    & (Join-Path $PSScriptRoot 'Start-PartD.ps1') -NoRecognition -NoBrowser `
        -GlassesSerial $GlassesSerial -PhoneSerial $PhoneSerial -PhoneIp $PhoneIp
    Write-Host "`n=== Part D v2 same room: remaining of 13 runs, compared with capture 1 ===" -ForegroundColor Cyan
    & (Join-Path $PSScriptRoot 'Start-PartDReplay.ps1') -PhoneIp $PhoneIp -RunIds $runIds `
        -Capture $Capture -Baseline $Baseline -PhoneSerial $PhoneSerial -GlassesSerial $GlassesSerial `
        -Label 'PartD-v2' -ExpectVariant 'v2-fast-resume'
    Write-Host "`nSame-room Part D finished at $(Get-Date -Format s)." -ForegroundColor Green
} finally {
    if (-not $NoPowerOff -and (Get-AdbState $GlassesSerial) -eq 'device') {
        Write-Host 'Powering off the glasses...' -ForegroundColor Cyan
        & adb -s $GlassesSerial shell reboot -p
    }
}
