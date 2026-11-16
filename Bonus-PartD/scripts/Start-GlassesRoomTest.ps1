[CmdletBinding()]
param(
    [string]$PhoneIp = '192.168.137.154',
    [string]$PhoneSerial = '15311FDD4000DA',
    [string]$GlassesUsbSerial = 'YM00DEC8P06388',
    [int]$AdbPort = 5555,
    [string]$PartACapture = './data/capture 5 glasses-room partA',
    [string]$PartDCapture = './data/capture 6 glasses-room partD-v2',
    # Warn (and ask) when the glasses' signal is weaker than this.
    [int]$MinRssi = -78,
    [switch]$SkipPartA
)
# Glasses-in-another-room test: Part A then Part D v2, 13 runs each (~1 h 50 min of runs).
# Only the glasses move; laptop hotspot and phone stay put. The glasses are controlled over
# network ADB, so glasses/both Wi-Fi outages are impossible (turning their Wi-Fi off would cut
# the control link). Runs per build, same fault schedule as capture 1 (inference off):
#   r01-normal-01..10-none           -> streaming over the longer glasses link
#   r01-wifi-02/05/08-none (phone)   -> 9 phone outages: recovery over that link
# Re-running resumes: completed runs are skipped and network ADB is reused if connected.
$ErrorActionPreference = 'Stop'
$repoRoot = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
Set-Location -LiteralPath $repoRoot
$pythonPath = Join-Path $repoRoot 'Bonus-PartC\.venv\Scripts\python.exe'
$runIds = @(1..10 | ForEach-Object { 'r01-normal-{0:D2}-none' -f $_ }) +
          @('r01-wifi-02-none', 'r01-wifi-05-none', 'r01-wifi-08-none')

function Get-AdbState([string]$Serial) {
    $line = (& adb devices) | Where-Object { $_ -match "^$([regex]::Escape($Serial))\s+(\S+)" } | Select-Object -First 1
    if ($line -match '\s(\S+)$') { return $Matches[1] }
    return $null
}
function Get-GlassesSignal([string]$Serial) {
    $info = (& adb -s $Serial shell 'dumpsys wifi 2>/dev/null | grep -m1 mWifiInfo') -join ' '
    $rssi = if ($info -match 'RSSI: (-?\d+)') { [int]$Matches[1] } else { $null }
    $link = if ($info -match 'Link speed: (\d+)Mbps') { [int]$Matches[1] } else { $null }
    $ssid = if ($info -match 'SSID: ([^,]+),') { $Matches[1] } else { '?' }
    [pscustomobject]@{ Time = (Get-Date).ToString('s'); Ssid = $ssid; RssiDbm = $rssi; LinkMbps = $link }
}
function Save-Signal([string]$Capture, [string]$When, $Signal) {
    $line = "$When`t$($Signal.Time)`tSSID=$($Signal.Ssid)`tRSSI=$($Signal.RssiDbm) dBm`tlink=$($Signal.LinkMbps) Mbps"
    Add-Content -LiteralPath (Join-Path (Resolve-Path -LiteralPath $Capture).Path 'glasses_signal.txt') -Value $line
}

if (Test-Path -LiteralPath (Join-Path $repoRoot 'Bonus-PartC\session.lock')) {
    throw 'Another capture session is running (Bonus-PartC\session.lock exists).'
}
if ((Get-AdbState $PhoneSerial) -ne 'device') { throw "Phone $PhoneSerial is not connected over USB." }

# --- 1. Switch the glasses to network ADB (needs USB once) -------------------------------
$glassesSerial = (& adb devices) | ForEach-Object { if ($_ -match "^(\d+\.\d+\.\d+\.\d+:$AdbPort)\s+device") { $Matches[1] } } |
    Select-Object -First 1
if (-not $glassesSerial) {
    if ((Get-AdbState $GlassesUsbSerial) -ne 'device') {
        throw "Glasses are neither on network ADB nor on USB. Plug them into the laptop once so network ADB can be enabled."
    }
    $ipLine = (& adb -s $GlassesUsbSerial shell 'ip -4 addr show wlan0') -join ' '
    if ($ipLine -notmatch 'inet (\d+\.\d+\.\d+\.\d+)') { throw 'Glasses are not on Wi-Fi; connect them to the hotspot first.' }
    $glassesIp = $Matches[1]
    Write-Host "Enabling network ADB on the glasses ($glassesIp`:$AdbPort)..." -ForegroundColor Cyan
    & adb -s $GlassesUsbSerial tcpip $AdbPort | Out-Host
    Start-Sleep -Seconds 4
    $glassesSerial = "${glassesIp}:$AdbPort"
    & adb connect $glassesSerial | Out-Host
    if ((Get-AdbState $glassesSerial) -ne 'device') { throw "Could not connect to $glassesSerial over Wi-Fi." }
}
Write-Host "Glasses reachable over Wi-Fi as $glassesSerial." -ForegroundColor Green

# --- 2. Move the glasses ------------------------------------------------------------------
if ((Get-AdbState $GlassesUsbSerial) -eq 'device') {
    Write-Host "`nNow: unplug the glasses from the laptop, take them to the other room, plug them into a"
    Write-Host 'wall charger and point them at something with normal motion/lighting. Leave them there.'
    Read-Host 'Press Enter once they are placed'
    $deadline = (Get-Date).AddMinutes(2)
    while ((Get-AdbState $GlassesUsbSerial) -eq 'device' -and (Get-Date) -lt $deadline) { Start-Sleep -Seconds 2 }
    if ((Get-AdbState $GlassesUsbSerial) -eq 'device') { throw 'Glasses are still connected over USB; unplug them from the laptop.' }
}
$deadline = (Get-Date).AddMinutes(2)
while ((Get-AdbState $glassesSerial) -ne 'device' -and (Get-Date) -lt $deadline) {
    & adb connect $glassesSerial | Out-Null; Start-Sleep -Seconds 3
}
if ((Get-AdbState $glassesSerial) -ne 'device') { throw "Lost network ADB to $glassesSerial after the move (out of range?)." }

# --- 3. Signal check ----------------------------------------------------------------------
$signal = Get-GlassesSignal $glassesSerial
Write-Host ("`nGlasses signal: SSID {0}, RSSI {1} dBm, link {2} Mbps" -f $signal.Ssid, $signal.RssiDbm, $signal.LinkMbps) -ForegroundColor Cyan
if ($null -eq $signal.RssiDbm -or $signal.RssiDbm -lt $MinRssi) {
    $answer = Read-Host "Signal is weaker than $MinRssi dBm; video may keep dropping. Continue anyway? (y/N)"
    if ($answer -notmatch '^[yY]') { throw 'Stopped before recording; move the glasses closer and re-run.' }
}

# --- 4. Part A ----------------------------------------------------------------------------
if (-not $SkipPartA) {
    Write-Host "`n=== Part A: installing the capture 1 APKs ===" -ForegroundColor Cyan
    & (Join-Path $repoRoot 'project A\scripts\Start-PartA.ps1') -SkipBuild -NoRecognition -NoBrowser `
        -GlassesSerial $glassesSerial -PhoneSerial $PhoneSerial -PhoneIp $PhoneIp
    $status = Invoke-RestMethod -TimeoutSec 5 -Uri "http://${PhoneIp}:8081/status"
    if ($status.build -eq 'PartD') { throw 'Phone still reports Part D after installing Part A.' }

    Write-Host "`n=== Part A: 13 runs (~55 min) ===" -ForegroundColor Cyan
    Save-Signal $PartACapture 'before' (Get-GlassesSignal $glassesSerial)
    $captureA = (Resolve-Path -LiteralPath $PartACapture).Path
    Start-Transcript -Path (Join-Path $captureA ('run-' + (Get-Date -Format 'yyyyMMdd-HHmmss') + '.console.log'))
    try {
        & $pythonPath -u -m partc.sessions run --root $captureA --phone-ip $PhoneIp `
            --phone-serial $PhoneSerial --glasses-serial $glassesSerial --run-ids @runIds
        if ($LASTEXITCODE -ne 0) { throw "Part A session stopped ($LASTEXITCODE); completed runs are kept." }
    } finally { Stop-Transcript }
    Save-Signal $PartACapture 'after' (Get-GlassesSignal $glassesSerial)
}

# --- 5. Part D v2 -------------------------------------------------------------------------
Write-Host "`n=== Part D v2: build and install ===" -ForegroundColor Cyan
& (Join-Path $PSScriptRoot 'Start-PartD.ps1') -NoRecognition -NoBrowser `
    -GlassesSerial $glassesSerial -PhoneSerial $PhoneSerial -PhoneIp $PhoneIp
Write-Host "`n=== Part D v2: 13 runs (~55 min), then comparison with Part A from this setup ===" -ForegroundColor Cyan
Save-Signal $PartDCapture 'before' (Get-GlassesSignal $glassesSerial)
& (Join-Path $PSScriptRoot 'Start-PartDReplay.ps1') -PhoneIp $PhoneIp -RunIds $runIds `
    -Capture $PartDCapture -Baseline $PartACapture `
    -PhoneSerial $PhoneSerial -GlassesSerial $glassesSerial `
    -Label 'PartD-v2' -ExpectVariant 'v2-fast-resume'
Save-Signal $PartDCapture 'after' (Get-GlassesSignal $glassesSerial)
Write-Host "`nAll done. Glasses signal log: glasses_signal.txt in each capture folder." -ForegroundColor Green
