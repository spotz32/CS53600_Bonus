[CmdletBinding()]
param(
    [ValidateSet('Both','PartA','PartD')][string]$Build = 'Both',
    [string]$PhoneIp,
    [string]$PhoneSerial,
    [string]$GlassesSerial,
    [string]$PartACapture = './data/gesture-PartA',
    [string]$PartDCapture = './data/gesture-PartD',
    [string]$Interface,
    [switch]$Rebuild
)

# One matched 300-second, recognition-on capture per streaming build. A second
# visible terminal presents all 11 gestures plus no-hand and unknown prompts.
$ErrorActionPreference = 'Stop'
$repoRoot = Split-Path -Parent $PSScriptRoot  # the Bonus-PartD folder
$python = Join-Path $repoRoot 'partC\.venv\Scripts\python.exe'
$env:PYTHONPATH = Join-Path $repoRoot 'partC\src'
$promptScript = Join-Path $repoRoot 'partC\scripts\Watch-GesturePrompts.ps1'
$partARoot = (Resolve-Path -LiteralPath (Join-Path $repoRoot $PartACapture)).Path
$partDRoot = (Resolve-Path -LiteralPath (Join-Path $repoRoot $PartDCapture)).Path
$runId = 'r01-normal-01-phone'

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
    param([object[]]$Devices, [ValidateSet('phone','glasses')][string]$Role,
          [string]$RequestedSerial, [string]$ExcludedSerial)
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
        throw "A distinct, authorized ADB serial is required for the $Role."
    }
    return $entered
}

function Get-WlanIpv4([string]$Serial) {
    $text = (& adb -s $Serial shell ip -4 addr show wlan0 2>$null) -join "`n"
    if ($text -match '\binet\s+(\d+\.\d+\.\d+\.\d+)/') { return $Matches[1] }
    return $null
}

function Assert-GesturePlan([string]$Root) {
    $plan = Get-Content -LiteralPath (Join-Path $Root 'session.json') -Raw | ConvertFrom-Json
    if ($plan.runs.Count -ne 1 -or $plan.runs[0].run_id -ne $runId -or
        $plan.runs[0].runtime -ne 'phone' -or $plan.runs[0].duration_s -ne 300) {
        throw "$Root is not the expected one-run gesture plan."
    }
    return $plan.runs[0]
}

function Start-GestureBlock {
    param([ValidateSet('PartA','PartD')][string]$Name, [string]$CaptureRoot)
    $launcher = if ($Name -eq 'PartA') {
        Join-Path $repoRoot 'partA\scripts\Start-PartA.ps1'
    } else {
        Join-Path $repoRoot 'scripts\Start-PartD.ps1'
    }
    $launchArgs = @{
        GlassesSerial = $GlassesSerial; PhoneSerial = $PhoneSerial; PhoneIp = $PhoneIp
        Recognition = $true; NoBrowser = $true
    }
    if (-not $Rebuild) { $launchArgs.SkipBuild = $true }

    Write-Host "`n=== Installing and starting $Name with phone recognition ===" -ForegroundColor Cyan
    & $launcher @launchArgs

    Write-Host "`nA prompt window will open. Verify each pose, press Enter, and hold it as instructed." -ForegroundColor Yellow
    Start-Process -FilePath 'powershell.exe' -ArgumentList @('-NoExit','-ExecutionPolicy','Bypass','-File',
        $promptScript,'-Capture',$CaptureRoot) | Out-Null

    $arguments = @('-u','-m','partc.sessions','run','--root',$CaptureRoot,
        '--phone-ip',$PhoneIp,'--phone-serial',$PhoneSerial,
        '--glasses-serial',$GlassesSerial,'--run-ids',$runId)
    if ($Interface) { $arguments += @('--interface',$Interface) }
    Push-Location (Join-Path $repoRoot 'partC')
    try { & $python @arguments } finally { Pop-Location }
    if ($LASTEXITCODE -ne 0) { throw "$Name gesture capture stopped with exit code $LASTEXITCODE." }
    Write-Host "$Name gesture capture completed and analyzed." -ForegroundColor Green
}

if (Test-Path (Join-Path $repoRoot 'partC\session.lock')) {
    throw 'Another Part C capture is active. Wait for it to finish before starting gesture validation.'
}
if (-not (Test-Path -LiteralPath $python)) { throw "Part C environment is missing: $python" }
$aRow = Assert-GesturePlan $partARoot
$dRow = Assert-GesturePlan $partDRoot
if (($aRow | ConvertTo-Json -Depth 8 -Compress) -ne ($dRow | ConvertTo-Json -Depth 8 -Compress)) {
    throw 'Part A and Part D gesture schedules are not identical.'
}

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
if ($Build -in @('Both','PartA')) { Start-GestureBlock -Name PartA -CaptureRoot $partARoot }
if ($Build -in @('Both','PartD')) { Start-GestureBlock -Name PartD -CaptureRoot $partDRoot }

if ($Build -eq 'Both') {
    & $python (Join-Path $PSScriptRoot 'compare_partd.py') --baseline $partARoot --partd $partDRoot --labels PartA PartD
    if ($LASTEXITCODE -ne 0) { throw "Gesture stream comparison failed with exit code $LASTEXITCODE." }
}
Write-Host "`nMatched gesture testing completed." -ForegroundColor Green
