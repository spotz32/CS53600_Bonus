[CmdletBinding()]
param(
    [string]$GlassesSerial = 'YM00DEC8P06371',
    [string]$PhoneSerial = 'c1a1aa06',
    [int]$StreamPort = 5000,
    [int]$RelayPort = 8081,
    [ValidateSet(0, 90, 180, 270)]
    [int]$Rotation = 0,
    [ValidateRange(15, 600)]
    [int]$WifiWaitSeconds = 120,
    [switch]$SkipBuild,
    [switch]$NoBrowser,
    [switch]$Run90SecondTest
)

$ErrorActionPreference = 'Stop'
$partAProjectRoot = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
$partAAdb = Join-Path $env:LOCALAPPDATA 'Android\Sdk\platform-tools\adb.exe'

if (-not (Test-Path -LiteralPath $partAAdb)) {
    throw "adb was not found at $partAAdb. Install Android SDK Platform Tools."
}

function Test-AuthorizedDevice {
    param([Parameter(Mandatory)][string]$Serial)

    $matchingLine = & $partAAdb devices |
        Where-Object { $_ -match "^$([regex]::Escape($Serial))\s+device$" }
    return $null -ne $matchingLine
}

function Get-WlanIpv4 {
    param([Parameter(Mandatory)][string]$Serial)

    $addressOutput = & $partAAdb -s $Serial shell ip -f inet addr show wlan0 2>$null
    $match = [regex]::Match(($addressOutput -join "`n"), 'inet\s+(\d{1,3}(?:\.\d{1,3}){3})/')
    if ($match.Success) {
        return $match.Groups[1].Value
    }
    return $null
}

function Require-Devices {
    $missing = @()
    if (-not (Test-AuthorizedDevice -Serial $PhoneSerial)) {
        $missing += "phone ($PhoneSerial)"
    }
    if (-not (Test-AuthorizedDevice -Serial $GlassesSerial)) {
        $missing += "glasses ($GlassesSerial)"
    }
    return $missing
}

Write-Host 'Checking ADB devices...' -ForegroundColor Cyan
& $partAAdb start-server | Out-Host
$partAMissing = @(Require-Devices)
if ($partAMissing.Count -gt 0) {
    Write-Warning "Missing authorized device(s): $($partAMissing -join ', '). Restarting ADB once."
    & $partAAdb kill-server | Out-Null
    & $partAAdb start-server | Out-Host
    Start-Sleep -Seconds 2
    $partAMissing = @(Require-Devices)
}

if ($partAMissing.Count -gt 0) {
    & $partAAdb devices -l | Out-Host
    $diagnostic = Join-Path $PSScriptRoot 'Diagnose-Devices.ps1'
    throw "Missing authorized device(s): $($partAMissing -join ', '). Reconnect USB, then run: & `"$diagnostic`""
}

Write-Host 'Both devices are authorized.' -ForegroundColor Green

$partAPhoneIp = Get-WlanIpv4 -Serial $PhoneSerial
if (-not $partAPhoneIp) {
    Write-Warning 'The phone has no Wi-Fi IPv4 address.'
    Write-Host 'Opening Wi-Fi settings on the phone. Connect it to the SAME Wi-Fi/hotspot as the Air2.' -ForegroundColor Yellow
    & $partAAdb -s $PhoneSerial shell svc wifi enable | Out-Null
    & $partAAdb -s $PhoneSerial shell input keyevent KEYCODE_WAKEUP | Out-Null
    & $partAAdb -s $PhoneSerial shell wm dismiss-keyguard | Out-Null
    & $partAAdb -s $PhoneSerial shell am start -a android.settings.WIFI_SETTINGS | Out-Host

    $deadline = (Get-Date).AddSeconds($WifiWaitSeconds)
    while (-not $partAPhoneIp -and (Get-Date) -lt $deadline) {
        Start-Sleep -Seconds 3
        $partAPhoneIp = Get-WlanIpv4 -Serial $PhoneSerial
    }
}

if (-not $partAPhoneIp) {
    throw "The phone did not obtain a Wi-Fi address within $WifiWaitSeconds seconds. Connect Wi-Fi and run this script again."
}

$partAGlassesIp = Get-WlanIpv4 -Serial $GlassesSerial
Write-Host "Phone Wi-Fi address:   $partAPhoneIp" -ForegroundColor Green
if ($partAGlassesIp) {
    Write-Host "Glasses Wi-Fi address: $partAGlassesIp" -ForegroundColor Green
} else {
    Write-Warning 'The glasses have no Wi-Fi IPv4 address. Connect them to the same network as the phone.'
}

if (-not $SkipBuild) {
    Write-Host 'Building both applications...' -ForegroundColor Cyan
    & (Join-Path $PSScriptRoot 'Build-PartA.ps1')
    if ($LASTEXITCODE -ne 0) {
        throw 'The Part A build failed.'
    }
}

$partARelayUrl = "http://${partAPhoneIp}:$RelayPort/"

if ($Run90SecondTest) {
    Write-Host 'Starting the complete 90-second test...' -ForegroundColor Cyan
    $testArguments = @{
        GlassesSerial = $GlassesSerial
        PhoneSerial = $PhoneSerial
        PhoneHost = $partAPhoneIp
        StreamPort = $StreamPort
        RelayPort = $RelayPort
        Rotation = $Rotation
        NoBuild = $true
    }
    if (-not $NoBrowser) {
        $testArguments.OpenBrowser = $true
    }
    & (Join-Path $PSScriptRoot 'Run-90SecondTest.ps1') @testArguments
    exit $LASTEXITCODE
}

& $partAAdb -s $GlassesSerial logcat -c
& $partAAdb -s $PhoneSerial logcat -c

Write-Host 'Installing and starting the phone receiver...' -ForegroundColor Cyan
& (Join-Path $PSScriptRoot 'Install-PartA.ps1') `
    -Role receiver `
    -Serial $PhoneSerial `
    -StreamPort $StreamPort `
    -RelayPort $RelayPort `
    -NoBuild

& $partAAdb -s $PhoneSerial shell input keyevent KEYCODE_WAKEUP | Out-Null
& $partAAdb -s $PhoneSerial shell wm dismiss-keyguard | Out-Null
Start-Sleep -Seconds 2

Write-Host 'Installing and starting the Air2 sender...' -ForegroundColor Cyan
& (Join-Path $PSScriptRoot 'Install-PartA.ps1') `
    -Role sender `
    -Serial $GlassesSerial `
    -PhoneHost $partAPhoneIp `
    -StreamPort $StreamPort `
    -Rotation $Rotation `
    -NoBuild

if (-not $NoBrowser) {
    Start-Sleep -Seconds 2
    Start-Process $partARelayUrl
}

Write-Host 'Waiting up to 20 seconds for a real camera frame...' -ForegroundColor Cyan
$partAFrameSeen = $false
for ($attempt = 0; $attempt -lt 10; $attempt++) {
    Start-Sleep -Seconds 2
    $receiverLog = & $partAAdb -s $PhoneSerial logcat -d -s 'CS536Receiver:I' '*:S'
    if ($receiverLog -match 'FRAME_RECEIVED') {
        $partAFrameSeen = $true
        break
    }
}

if ($partAFrameSeen) {
    Write-Host 'SUCCESS: the phone received camera frames from the Air2.' -ForegroundColor Green
} else {
    Write-Warning 'No frame was confirmed. Keep the phone unlocked and receiver foregrounded; verify both devices are on a peer-to-peer-capable network.'
    Write-Host 'Sender log:' -ForegroundColor Yellow
    & $partAAdb -s $GlassesSerial logcat -d -s 'CS536Sender:I' '*:S' | Select-Object -Last 12
    Write-Host 'Receiver log:' -ForegroundColor Yellow
    & $partAAdb -s $PhoneSerial logcat -d -s 'CS536Receiver:I' '*:S' | Select-Object -Last 12
}

try {
    $health = Invoke-RestMethod -Uri "${partARelayUrl}health" -TimeoutSec 5
    Write-Host "Laptop relay health: $($health | ConvertTo-Json -Compress)" -ForegroundColor Green
} catch {
    Write-Warning "The laptop could not reach ${partARelayUrl}health. Check client isolation, VPN, and that the phone remains unlocked."
}

Write-Host "Laptop stream: $partARelayUrl" -ForegroundColor Cyan
Write-Host 'For the graded run, rerun this script with -SkipBuild -Run90SecondTest.' -ForegroundColor Cyan

