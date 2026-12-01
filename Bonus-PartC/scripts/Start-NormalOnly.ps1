[CmdletBinding()]
param(
    [string]$Capture = './data/capture 2',
    [string]$PhoneIp,
    [string]$PhoneSerial,
    [string]$GlassesSerial,
    [string]$Interface,
    [switch]$NoPromptWindow,
    [switch]$PromptLoop
)
# Runs only the 'normal' condition of a prepared session: 10 inference-off + 10
# inference-on slots (20 x 210 s, roughly 80 minutes). Wi-Fi/loss slots stay pending.
# Unless -NoPromptWindow is given, a second window follows each run and starts the
# verified gesture prompts automatically.
$ErrorActionPreference = 'Stop'
$partcRoot = Split-Path -Parent $PSScriptRoot
Set-Location -LiteralPath $partcRoot
$pythonPath = Join-Path $partcRoot '.venv\Scripts\python.exe'
$captureRoot = (Resolve-Path -LiteralPath $Capture).Path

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
    foreach ($device in $Devices) {
        Write-Host "  $($device.Serial)  $($device.Details)"
    }
    $entered = (Read-Host "Enter the ADB serial for the $Role").Trim()
    if (-not $entered -or -not ($Devices.Serial -contains $entered) -or $entered -eq $ExcludedSerial) {
        throw "A distinct, connected, authorized ADB serial is required for the $Role."
    }
    return $entered
}

function Get-WlanIpv4 {
    param([Parameter(Mandatory)][string]$Serial)
    $addressText = (& adb -s $Serial shell ip -4 addr show wlan0 2>$null) -join "`n"
    if ($addressText -match '\binet\s+(\d+\.\d+\.\d+\.\d+)/') { return $Matches[1] }
    return $null
}

if ($PromptLoop) {
    # Prompt helper: waits for each new active run, then runs its prompts.
    $Host.UI.RawUI.WindowTitle = "Part C prompts - $captureRoot"
    $statePath = Join-Path $captureRoot 'state\active_run.json'
    $lastRun = $null
    Write-Host 'Waiting for runs. Close this window when the session finishes.'
    while ($true) {
        if (Test-Path -LiteralPath $statePath) {
            try { $runId = (Get-Content -LiteralPath $statePath -Raw | ConvertFrom-Json).run_id } catch { $runId = $null }
            if ($runId -and $runId -ne $lastRun) {
                $lastRun = $runId
                Write-Host "`n===== $runId =====" -ForegroundColor Cyan
                & $pythonPath -m partc.sessions prompt --root $captureRoot
                Write-Host "Prompts for $runId finished. Waiting for the next run..."
            }
        }
        Start-Sleep -Milliseconds 500
    }
}

# Preflight checks.
if (-not (Test-Path -LiteralPath (Join-Path $captureRoot 'session.json'))) {
    throw "No session.json in $captureRoot. Prepare the session first."
}
$study = Get-CimInstance Win32_Process -Filter "Name='python.exe'" |
    Where-Object { $_.CommandLine -match 'partc\.paired_validation' }
if ($study) { throw 'The k-fold phone benchmark is still running; wait for it to finish (it uses the phone).' }

$devices = @(Get-AuthorizedDevices)
if ($devices.Count -lt 2) {
    throw 'Part C requires two authorized ADB devices. Connect the phone and Air 2 by USB (or ADB over Wi-Fi) and accept USB debugging.'
}
$GlassesSerial = Select-AdbDevice -Devices $devices -Role glasses -RequestedSerial $GlassesSerial -ExcludedSerial $PhoneSerial
$PhoneSerial = Select-AdbDevice -Devices $devices -Role phone -RequestedSerial $PhoneSerial -ExcludedSerial $GlassesSerial
Write-Host "Selected glasses: $GlassesSerial" -ForegroundColor Cyan
Write-Host "Selected phone:   $PhoneSerial" -ForegroundColor Cyan

if (-not $PhoneIp) {
    $PhoneIp = Get-WlanIpv4 -Serial $PhoneSerial
    if ($PhoneIp) {
        Write-Host "Detected phone Wi-Fi IP: $PhoneIp" -ForegroundColor Cyan
    } else {
        $PhoneIp = (Read-Host 'Phone Wi-Fi IP (shown in the receiver app)').Trim()
    }
}
$parsedIp = $null
if (-not [System.Net.IPAddress]::TryParse($PhoneIp, [ref]$parsedIp) -or
    $parsedIp.AddressFamily -ne [System.Net.Sockets.AddressFamily]::InterNetwork) {
    throw "Invalid IPv4 phone address: '$PhoneIp'"
}
try {
    Invoke-WebRequest -UseBasicParsing -TimeoutSec 5 -Uri "http://${PhoneIp}:8081/" | Out-Null
} catch {
    if (-not $_.Exception.Response) { throw "Phone relay at http://${PhoneIp}:8081 is unreachable. Check the IP and that the receiver app is running." }
}

if (-not $NoPromptWindow) {
    Start-Process powershell -ArgumentList @('-NoExit','-ExecutionPolicy','Bypass','-File', $PSCommandPath,
        '-Capture', "`"$captureRoot`"", '-PhoneIp', $PhoneIp, '-PromptLoop') | Out-Null
}

$Host.UI.RawUI.WindowTitle = "Part C normal-only (20 runs) - $captureRoot"
$arguments = @('-u','-m','partc.sessions','run','--root',$captureRoot,'--phone-ip',$PhoneIp,
               '--phone-serial',$PhoneSerial,'--glasses-serial',$GlassesSerial,'--conditions','normal')
if ($Interface) { $arguments += @('--interface',$Interface) }
Start-Transcript -Path (Join-Path $captureRoot ('normal-only-' + (Get-Date -Format 'yyyyMMdd-HHmmss') + '.console.log'))
try {
    & $pythonPath @arguments
    if ($LASTEXITCODE -ne 0) { throw "Session stopped ($LASTEXITCODE). Completed runs are kept; re-running skips them." }
    Write-Host 'All 20 normal runs completed and analyzed. See processed/ and figures/.' -ForegroundColor Green
} finally {
    Stop-Transcript
}
