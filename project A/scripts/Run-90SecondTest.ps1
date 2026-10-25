[CmdletBinding()]
param(
    [Parameter(Mandatory)]
    [string]$GlassesSerial,

    [Parameter(Mandatory)]
    [string]$PhoneSerial,

    [Parameter(Mandatory)]
    [string]$PhoneHost,

    [int]$StreamPort = 5000,
    [int]$RelayPort = 8081,
    [ValidateSet(0, 90, 180, 270)]
    [int]$Rotation = 0,
    [switch]$NoBuild,
    [switch]$OpenBrowser
)

$ErrorActionPreference = 'Stop'
$partAProjectRoot = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
$partAAdb = Join-Path $env:LOCALAPPDATA 'Android\Sdk\platform-tools\adb.exe'

if (-not $NoBuild) {
    & (Join-Path $PSScriptRoot 'Build-PartA.ps1') -SkipLint
}

& $partAAdb -s $GlassesSerial logcat -c
& $partAAdb -s $PhoneSerial logcat -c

& (Join-Path $PSScriptRoot 'Install-PartA.ps1') `
    -Role receiver `
    -Serial $PhoneSerial `
    -StreamPort $StreamPort `
    -RelayPort $RelayPort `
    -NoBuild `
    -Run90SecondTest

Start-Sleep -Seconds 2

& (Join-Path $PSScriptRoot 'Install-PartA.ps1') `
    -Role sender `
    -Serial $GlassesSerial `
    -PhoneHost $PhoneHost `
    -StreamPort $StreamPort `
    -Rotation $Rotation `
    -NoBuild

Write-Host "Open http://${PhoneHost}:$RelayPort/ on the laptop to include the relay in the demo."
if ($OpenBrowser) {
    Start-Process "http://${PhoneHost}:$RelayPort/"
}
Start-Sleep -Seconds 3
try {
    $partAHealth = Invoke-RestMethod -Uri "http://${PhoneHost}:$RelayPort/health" -TimeoutSec 5
    Write-Host "Laptop-to-phone relay health: $($partAHealth | ConvertTo-Json -Compress)" -ForegroundColor Green
} catch {
    Write-Warning "Laptop could not reach the phone relay. Check firewall/client isolation: $($_.Exception.Message)"
}

for ($partARemaining = 90; $partARemaining -gt 0; $partARemaining -= 5) {
    Write-Progress -Activity 'CS 536 continuous-stream test' `
        -Status "$partARemaining seconds remaining" `
        -PercentComplete ((90 - $partARemaining) / 90 * 100)
    Start-Sleep -Seconds 5
}
Start-Sleep -Seconds 3
Write-Progress -Activity 'CS 536 continuous-stream test' -Completed

$partAResultDirectory = Join-Path $partAProjectRoot `
    ('test-results\' + (Get-Date -Format 'yyyyMMdd-HHmmss'))
New-Item -ItemType Directory -Path $partAResultDirectory -Force | Out-Null
$partASenderLog = & $partAAdb -s $GlassesSerial logcat -d -s 'CS536Sender:I' '*:S'
$partAReceiverLog = & $partAAdb -s $PhoneSerial logcat -d -s 'CS536Receiver:I' '*:S'
$partASenderLog | Set-Content -LiteralPath (Join-Path $partAResultDirectory 'sender-logcat.txt')
$partAReceiverLog | Set-Content -LiteralPath (Join-Path $partAResultDirectory 'receiver-logcat.txt')

if ($partAReceiverLog -match 'TEST_90S_PASS') {
    Write-Host "PASS: the receiver reported a continuous 90-second test." -ForegroundColor Green
} else {
    Write-Warning 'The receiver did not report TEST_90S_PASS. Review the saved logs and phone UI.'
}
Write-Host "Logs saved in: $partAResultDirectory"

