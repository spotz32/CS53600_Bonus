[CmdletBinding()]
param(
    [ValidateSet('Both','PartA','PartD')][string]$Build = 'Both',
    [string]$PhoneIp,
    [string]$PhoneSerial,
    [string]$GlassesSerial,
    [string]$PartACapture = './data/attwifi-PartA',
    [string]$PartDCapture = './data/attwifi-PartD',
    [string]$ExpectedSsid,
    [string]$Interface,
    [switch]$Rebuild
)

# Ten matched 150-second runs per build: 25 minutes of measured time, leaving
# about five minutes for app/stream restarts. Each Wi-Fi run performs three
# five-second outages. The selected set covers glasses (3 runs), phone (3),
# and both devices (2), plus two uninterrupted runs.
$ErrorActionPreference = 'Stop'
$repoRoot = Split-Path -Parent $PSScriptRoot  # the Bonus-PartD folder
$python = Join-Path $repoRoot 'partC\.venv\Scripts\python.exe'
$env:PYTHONPATH = Join-Path $repoRoot 'partC\src'
$partARoot = (Resolve-Path -LiteralPath (Join-Path $repoRoot $PartACapture)).Path
$partDRoot = (Resolve-Path -LiteralPath (Join-Path $repoRoot $PartDCapture)).Path
$runIds = @(
    'r01-normal-01-none', 'r01-normal-02-none',
    'r01-wifi-01-none', 'r01-wifi-02-none', 'r01-wifi-03-none',
    'r01-wifi-04-none', 'r01-wifi-05-none', 'r01-wifi-06-none',
    'r01-wifi-07-none', 'r01-wifi-08-none'
)

function Get-AuthorizedDevices {
    $result = @()
    foreach ($line in (& adb devices -l)) {
        if ($line -match '^(\S+)\s+device\b(.*)$' -and $Matches[1] -notlike 'emulator-*') {
            $details = $Matches[2]
            $result += [pscustomobject]@{
                Serial = $Matches[1]
                Details = $details.Trim()
                IsGlasses = $details -match '(?i)(air[_-]?2|ima02|inmo)'
            }
        }
    }
    return @($result)
}

function Select-AdbDevice {
    param(
        [Parameter(Mandatory)][object[]]$Devices,
        [Parameter(Mandatory)][ValidateSet('phone','glasses')][string]$Role,
        [string]$RequestedSerial,
        [string]$ExcludedSerial
    )
    if ($RequestedSerial) {
        if (-not ($Devices.Serial -contains $RequestedSerial)) {
            throw "$Role ADB device '$RequestedSerial' is not connected and authorized."
        }
        return $RequestedSerial
    }
    $candidates = if ($Role -eq 'glasses') {
        @($Devices | Where-Object { $_.IsGlasses -and $_.Serial -ne $ExcludedSerial })
    } else {
        @($Devices | Where-Object { -not $_.IsGlasses -and $_.Serial -ne $ExcludedSerial })
    }
    if ($candidates.Count -eq 1) { return $candidates[0].Serial }
    Write-Host "Unable to uniquely detect the $Role through ADB." -ForegroundColor Yellow
    foreach ($device in $Devices) { Write-Host "  $($device.Serial)  $($device.Details)" }
    $entered = (Read-Host "Enter the ADB serial for the $Role").Trim()
    if (-not $entered -or -not ($Devices.Serial -contains $entered) -or $entered -eq $ExcludedSerial) {
        throw "A distinct, connected, authorized ADB serial is required for the $Role."
    }
    return $entered
}

function Get-WlanIpv4([string]$Serial) {
    $text = (& adb -s $Serial shell ip -4 addr show wlan0 2>$null) -join "`n"
    if ($text -match '\binet\s+(\d+\.\d+\.\d+\.\d+)/') { return $Matches[1] }
    return $null
}

function Assert-CapturePlan([string]$Root) {
    $path = Join-Path $Root 'session.json'
    if (-not (Test-Path -LiteralPath $path)) { throw "Missing capture plan: $path" }
    $plan = Get-Content -LiteralPath $path -Raw | ConvertFrom-Json
    $selected = @($plan.runs | Where-Object { $_.run_id -in $runIds })
    if ($selected.Count -ne 10) { throw "$path does not contain all ten attwifi run IDs." }
    if (@($selected | Where-Object { $_.duration_s -ne 150 }).Count) {
        throw "$path is not the 150-second attwifi plan."
    }
    return $selected
}

function Start-CaptureBlock {
    param(
        [Parameter(Mandatory)][ValidateSet('PartA','PartD')][string]$Name,
        [Parameter(Mandatory)][string]$CaptureRoot
    )
    $launcher = if ($Name -eq 'PartA') {
        Join-Path $repoRoot 'partA\scripts\Start-PartA.ps1'
    } else {
        Join-Path $repoRoot 'scripts\Start-PartD.ps1'
    }
    $launchArgs = @{
        GlassesSerial = $GlassesSerial
        PhoneSerial = $PhoneSerial
        PhoneIp = $PhoneIp
        NoRecognition = $true
        NoBrowser = $true
    }
    if (-not $Rebuild) { $launchArgs.SkipBuild = $true }

    Write-Host "`n=== Installing and starting $Name ===" -ForegroundColor Cyan
    & $launcher @launchArgs

    Write-Host "`n=== $Name attwifi: 10 runs, 150 seconds each ===" -ForegroundColor Cyan
    $arguments = @('-u','-m','partc.sessions','run','--root',$CaptureRoot,
        '--phone-ip',$PhoneIp,'--phone-serial',$PhoneSerial,
        '--glasses-serial',$GlassesSerial,'--run-ids') + $runIds
    if ($ExpectedSsid) { $arguments += @('--expected-ssid',$ExpectedSsid) }
    if ($Interface) { $arguments += @('--interface',$Interface) }
    $timer = [System.Diagnostics.Stopwatch]::StartNew()
    Push-Location (Join-Path $repoRoot 'partC')
    try { & $python @arguments } finally { Pop-Location; $timer.Stop() }
    if ($LASTEXITCODE -ne 0) { throw "$Name capture stopped with exit code $LASTEXITCODE." }
    Write-Host "$Name capture finished in $([math]::Round($timer.Elapsed.TotalMinutes, 1)) minutes." -ForegroundColor Green
    if ($timer.Elapsed.TotalMinutes -gt 30) {
        Write-Warning "$Name exceeded 30 wall-clock minutes because setup/recovery took longer than the five-minute margin. Measured run time remains 25 minutes."
    }
}

if (-not (Test-Path -LiteralPath $python)) { throw "Part C environment is missing: $python" }
$aPlan = Assert-CapturePlan $partARoot
$dPlan = Assert-CapturePlan $partDRoot
$aPlanJson = $aPlan | ConvertTo-Json -Depth 8 -Compress
$dPlanJson = $dPlan | ConvertTo-Json -Depth 8 -Compress
if ($aPlanJson -ne $dPlanJson) { throw 'Part A and Part D selected schedules are not identical.' }

$devices = @(Get-AuthorizedDevices)
if ($devices.Count -lt 2) { throw 'Connect and authorize the phone and Air 2 through ADB.' }
$GlassesSerial = Select-AdbDevice -Devices $devices -Role glasses `
    -RequestedSerial $GlassesSerial -ExcludedSerial $PhoneSerial
$PhoneSerial = Select-AdbDevice -Devices $devices -Role phone `
    -RequestedSerial $PhoneSerial -ExcludedSerial $GlassesSerial
if (-not $PhoneIp) {
    $PhoneIp = Get-WlanIpv4 $PhoneSerial
    if (-not $PhoneIp) { $PhoneIp = (Read-Host 'Phone Wi-Fi IP shown by the receiver app').Trim() }
}
$parsedIp = $null
if (-not [System.Net.IPAddress]::TryParse($PhoneIp, [ref]$parsedIp) -or
    $parsedIp.AddressFamily -ne [System.Net.Sockets.AddressFamily]::InterNetwork) {
    throw "Invalid phone IPv4 address: '$PhoneIp'"
}

Write-Host "Glasses: $GlassesSerial" -ForegroundColor Cyan
Write-Host "Phone:   $PhoneSerial ($PhoneIp)" -ForegroundColor Cyan
Write-Host 'Protocol per build: 2 normal + 8 Wi-Fi runs; 24 total five-second outages.' -ForegroundColor Cyan
Write-Host 'Keep both USB cables connected for ADB-controlled disconnects and log collection.' -ForegroundColor Yellow

if ($Build -in @('Both','PartA')) { Start-CaptureBlock -Name PartA -CaptureRoot $partARoot }
if ($Build -in @('Both','PartD')) { Start-CaptureBlock -Name PartD -CaptureRoot $partDRoot }

if ($Build -eq 'Both') {
    Write-Host "`n=== Matched Part D versus Part A comparison ===" -ForegroundColor Cyan
    & $python (Join-Path $PSScriptRoot 'compare_partd.py') --baseline $partARoot --partd $partDRoot --labels PartA PartD
    if ($LASTEXITCODE -ne 0) { throw "Comparison failed with exit code $LASTEXITCODE." }
}

Write-Host "`nattwifi capture work completed." -ForegroundColor Green
