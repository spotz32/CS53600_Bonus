[CmdletBinding()]
param(
    # Name of the iPhone's Personal Hotspot (Settings > General > About > Name).
    [Parameter(Mandatory)][string]$Ssid,
    # Where you are, e.g. 'Campus, Lawson B160 lab' or 'Home, living room'.
    [Parameter(Mandatory)][string]$Location,
    # Minimal: the least a new setting needs for Part C - 10 normal Part A runs (150 s each,
    #          the harness minimum), about 25 measured minutes.
    # Matched: Part A vs Part D with Wi-Fi outages, same plan as data/attwifi-* (about 50 min).
    [ValidateSet('Minimal','Matched')][string]$Plan = 'Minimal',
    # Matched plan only.
    [ValidateSet('Both','PartA','PartD')][string]$Build = 'Both',
    # Cellular indicator on the iPhone (5G, 5G UW, LTE); prompted for if omitted.
    [string]$Cellular,
    # Short folder label; defaults to a slug of -Location.
    [string]$Label,
    [string]$PhoneSerial,
    [string]$GlassesSerial,
    [switch]$Rebuild,
    # Only check the devices and network, then stop.
    [switch]$CheckOnly
)

# Matched Part A / Part D capture over an iPhone Personal Hotspot (the "5G" setting).
#
# The Air 2, the Android receiver phone and the laptop all join the iPhone's hotspot.
# The iPhone is only the access point; the receiver app still runs on the Android phone.
# Video stays on the iPhone's local Wi-Fi; the cellular 5G link carries only internet traffic.
#
# Plan: the same 10 run IDs, schedule and seed as data/attwifi-*: 2 normal runs and 8 Wi-Fi
# runs (3 glasses, 3 phone and 2 both-device outages of 5 s at 60/80/100 s), 150 s each.
# That is 10 runs per build and 25 measured minutes per build.

$ErrorActionPreference = 'Stop'
$repoRoot = Split-Path -Parent $PSScriptRoot  # the Bonus-PartD folder
$python = Join-Path $repoRoot 'partC\.venv\Scripts\python.exe'
$comparison = Join-Path $PSScriptRoot 'Start-AttWifiComparison.ps1'
$runIds = if ($Plan -eq 'Minimal') {
    1..10 | ForEach-Object { 'r01-normal-{0:D2}-none' -f $_ }
} else {
    @('r01-normal-01-none', 'r01-normal-02-none',
      'r01-wifi-01-none', 'r01-wifi-02-none', 'r01-wifi-03-none',
      'r01-wifi-04-none', 'r01-wifi-05-none', 'r01-wifi-06-none',
      'r01-wifi-07-none', 'r01-wifi-08-none')
}

if ($Ssid -match '[^\x20-\x7E]') {
    throw ("Hotspot name '$Ssid' has non-ASCII characters (an iPhone's default name uses a curly " +
        "apostrophe, as in Gavin's iPhone with a curly quote). ADB and PowerShell can mangle them, which breaks the " +
        "network guard. Rename the iPhone in Settings > General > About > Name (e.g. GavinIPhone), " +
        "rejoin all three devices, and pass that name.")
}
$env:PYTHONPATH = Join-Path $repoRoot 'partC\src'

if (-not $Label) {
    $Label = ($Location.ToLowerInvariant() -replace '[^a-z0-9]+', '-').Trim('-')
    if ($Label.Length -gt 40) { $Label = $Label.Substring(0, 40).Trim('-') }
}
# Matched captures get their own folders; the Minimal plan's run list differs.
$captureBase = if ($Plan -eq 'Matched') { "iphone5g-$Label-matched" } else { "iphone5g-$Label" }
$captures = [ordered]@{ PartA = Join-Path $repoRoot "data\$captureBase-PartA" }
if ($Plan -eq 'Matched') { $captures.PartD = Join-Path $repoRoot "data\$captureBase-PartD" }

function Get-AuthorizedDevices {
    $result = @()
    foreach ($line in (& adb devices -l)) {
        if ($line -match '^(\S+)\s+device\b(.*)$' -and $Matches[1] -notlike 'emulator-*') {
            $result += [pscustomobject]@{
                Serial = $Matches[1]
                IsGlasses = $Matches[2] -match '(?i)(air[_-]?2|ima02|inmo)'
            }
        }
    }
    return @($result)
}

function Get-DeviceWifi([string]$Serial) {
    $dump = (& adb -s $Serial shell dumpsys wifi 2>$null) -join "`n"
    $info = [ordered]@{ ssid = $null; rssi_dbm = $null; frequency_mhz = $null; link_mbps = $null; ipv4 = $null }
    if ($dump -match '(?m)^mWifiInfo\s+SSID:\s*"?([^",]+)"?,\s+BSSID:([^\r\n]*)') {
        $info.ssid = $Matches[1].Trim()
        $line = $Matches[2]
        if ($line -match 'RSSI:\s*(-?\d+)') { $info.rssi_dbm = [int]$Matches[1] }
        if ($line -match 'Frequency:\s*(\d+)') { $info.frequency_mhz = [int]$Matches[1] }
        if ($line -match 'Link speed:\s*(\d+)') { $info.link_mbps = [int]$Matches[1] }
    }
    $addr = (& adb -s $Serial shell ip -4 addr show wlan0 2>$null) -join "`n"
    if ($addr -match '\binet\s+(\d+\.\d+\.\d+\.\d+)/') { $info.ipv4 = $Matches[1] }
    return [pscustomobject]$info
}

function Get-LaptopWifi {
    $text = (& netsh wlan show interfaces) -join "`n"
    $ssid = if ($text -match '(?m)^\s*SSID\s*:\s*(.+)$') { $Matches[1].Trim() } else { $null }
    $band = if ($text -match '(?m)^\s*Band\s*:\s*(.+)$') { $Matches[1].Trim() } else { $null }
    return [pscustomobject]@{ ssid = $ssid; band = $band }
}

# --- Devices ---------------------------------------------------------------------------
$devices = @(Get-AuthorizedDevices)
if (-not $GlassesSerial) {
    $g = @($devices | Where-Object IsGlasses)
    if ($g.Count -ne 1) { throw 'Connect the Air 2 over USB (or pass -GlassesSerial).' }
    $GlassesSerial = $g[0].Serial
}
if (-not $PhoneSerial) {
    $p = @($devices | Where-Object { -not $_.IsGlasses })
    if ($p.Count -ne 1) { throw 'Connect exactly one Android receiver phone over USB (or pass -PhoneSerial).' }
    $PhoneSerial = $p[0].Serial
}

# --- Network pre-flight ------------------------------------------------------------------
$problems = @()
$glassesWifi = Get-DeviceWifi $GlassesSerial
$phoneWifi = Get-DeviceWifi $PhoneSerial
$laptopWifi = Get-LaptopWifi

if ($glassesWifi.ssid -ne $Ssid) { $problems += "Glasses are on '$($glassesWifi.ssid)'; join '$Ssid'." }
if ($phoneWifi.ssid -ne $Ssid) { $problems += "Phone is on '$($phoneWifi.ssid)'; join '$Ssid'." }
if ($laptopWifi.ssid -ne $Ssid) {
    $problems += "Laptop Wi-Fi is on '$($laptopWifi.ssid)'; join '$Ssid' (the harness polls the phone over Wi-Fi)."
}
if (-not $phoneWifi.ipv4) { $problems += 'Phone has no Wi-Fi IPv4 address.' }
if ($glassesWifi.ipv4 -and $phoneWifi.ipv4) {
    $gNet = ($glassesWifi.ipv4 -split '\.')[0..2] -join '.'
    $pNet = ($phoneWifi.ipv4 -split '\.')[0..2] -join '.'
    if ($gNet -ne $pNet) { $problems += "Glasses ($($glassesWifi.ipv4)) and phone ($($phoneWifi.ipv4)) are on different subnets." }
}
# A running Windows Mobile Hotspot invites the devices to rejoin it after an outage.
$windowsHotspot = (& ipconfig) -match '192\.168\.137\.1\b'
if ($windowsHotspot) { $problems += 'Windows Mobile Hotspot is still on (192.168.137.1). Turn it off in Settings > Network > Mobile hotspot.' }

Write-Host "Glasses: $GlassesSerial  $($glassesWifi.ssid)  $($glassesWifi.ipv4)  RSSI $($glassesWifi.rssi_dbm) dBm  $($glassesWifi.frequency_mhz) MHz" -ForegroundColor Cyan
Write-Host "Phone:   $PhoneSerial  $($phoneWifi.ssid)  $($phoneWifi.ipv4)  RSSI $($phoneWifi.rssi_dbm) dBm  $($phoneWifi.frequency_mhz) MHz" -ForegroundColor Cyan
Write-Host "Laptop:  $($laptopWifi.ssid)  $($laptopWifi.band)" -ForegroundColor Cyan

if ($phoneWifi.ipv4 -and $phoneWifi.ipv4 -notlike '172.20.10.*') {
    Write-Warning "Phone address $($phoneWifi.ipv4) is not in the usual iPhone hotspot range 172.20.10.x. Check that '$Ssid' is the iPhone."
}
foreach ($w in @($glassesWifi, $phoneWifi)) {
    if ($w.frequency_mhz -and $w.frequency_mhz -lt 3000) {
        Write-Warning "A device is on 2.4 GHz. For 5 GHz, turn OFF 'Maximize Compatibility' in the iPhone's Personal Hotspot settings, then rejoin."
        break
    }
}
if ($problems.Count) {
    $problems | ForEach-Object { Write-Host "  - $_" -ForegroundColor Red }
    throw 'Network pre-flight failed; nothing was recorded.'
}
Write-Host 'Network pre-flight passed.' -ForegroundColor Green
if ($CheckOnly) { return }

Write-Host @'
Before starting, on the iPhone:
  - Keep Personal Hotspot on, and the iPhone unlocked on the Personal Hotspot screen if possible.
  - Turn off Low Data Mode (Settings > Cellular > Cellular Data Options).
  - Note the cellular indicator (5G / 5G UW / LTE); it goes into the run metadata below.
'@ -ForegroundColor Yellow
$cellular = if ($Cellular) { $Cellular.Trim() } else {
    (Read-Host 'Cellular indicator shown on the iPhone (e.g. 5G, 5G UW, LTE)').Trim()
}
if (-not $cellular) { $cellular = 'not recorded' }

# --- Prepare matched capture folders --------------------------------------------------------
$network = "iPhone Personal Hotspot ($cellular cellular backhaul)"
$route = 'Air 2 -> iPhone hotspot WLAN -> Android phone; phone relay -> laptop on the same iPhone hotspot. ' +
         'Video stays on the hotspot WLAN; cellular carries only internet traffic.'
$setting = if ($Plan -eq 'Minimal') {
    "$Location; iPhone hotspot '$Ssid'; Part A streaming, recognition off, normal use"
} else {
    "$Location; iPhone hotspot '$Ssid'; same wearer, placement and motion for matched Part A and Part D runs"
}
foreach ($name in @($captures.Keys)) {
    $root = $captures[$name]
    if (Test-Path -LiteralPath (Join-Path $root 'session.json')) {
        Write-Host "Resuming existing $name capture: $root" -ForegroundColor Cyan
        continue
    }
    & $python -m partc.sessions prepare --root $root --setting $setting --network $network `
        --route $route --scenario "iphone5g_$($Label -replace '-', '_')" `
        --duration 150 --seed 536 --run-ids @runIds
    if ($LASTEXITCODE -ne 0) { throw "Could not prepare $root." }
    [ordered]@{
        date = (Get-Date -Format 'yyyy-MM-dd')
        location = $Location
        hotspot_ssid = $Ssid
        cellular_indicator = $cellular
        windows_hotspot_off = $true
        glasses = $glassesWifi
        phone = $phoneWifi
        laptop = $laptopWifi
        note = 'Measured at preparation time. The iPhone is the access point only; the receiver is the Android phone.'
    } | ConvertTo-Json -Depth 4 | Set-Content -LiteralPath (Join-Path $root 'iphone-hotspot.json') -Encoding utf8
}

# --- Run ----------------------------------------------------------------------------------------
if ($Plan -eq 'Minimal') {
    $launcher = Join-Path $repoRoot 'partA\scripts\Start-PartA.ps1'
    $launchArgs = @{
        GlassesSerial = $GlassesSerial; PhoneSerial = $PhoneSerial; PhoneIp = $phoneWifi.ipv4
        NoRecognition = $true; NoBrowser = $true
    }
    if (-not $Rebuild) { $launchArgs.SkipBuild = $true }
    Write-Host "`n=== Installing and starting Part A ===" -ForegroundColor Cyan
    & $launcher @launchArgs
    Write-Host "`n=== Part A on '$Ssid': 10 normal runs, 150 seconds each ===" -ForegroundColor Cyan
    $arguments = @('-u','-m','partc.sessions','run','--root',$captures.PartA,
        '--phone-ip',$phoneWifi.ipv4,'--phone-serial',$PhoneSerial,
        '--glasses-serial',$GlassesSerial,'--expected-ssid',$Ssid,'--run-ids') + $runIds
    $timer = [System.Diagnostics.Stopwatch]::StartNew()
    Push-Location (Join-Path $repoRoot 'partC')
    try { & $python @arguments } finally { Pop-Location; $timer.Stop() }
    if ($LASTEXITCODE -ne 0) { throw "Capture stopped with exit code $LASTEXITCODE; rerun the same command to resume." }
    Write-Host "Finished in $([math]::Round($timer.Elapsed.TotalMinutes, 1)) minutes. Results: $($captures.PartA)" -ForegroundColor Green
    return
}
$arguments = @{
    Build = $Build
    PhoneIp = $phoneWifi.ipv4
    PhoneSerial = $PhoneSerial
    GlassesSerial = $GlassesSerial
    PartACapture = "./data/$captureBase-PartA"
    PartDCapture = "./data/$captureBase-PartD"
    ExpectedSsid = $Ssid
    Rebuild = $Rebuild
}
& $comparison @arguments
Write-Host "`nResults: data\$captureBase-PartA and data\$captureBase-PartD (processed\ and figures\ in each)." -ForegroundColor Green
