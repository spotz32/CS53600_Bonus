[CmdletBinding()]
param(
    [string]$Capture = './data/capture 2',
    [Parameter(Mandatory)][string]$PhoneIp,
    [string]$PhoneSerial = '15311FDD4000DA',
    [string]$GlassesSerial = 'YM00DEC8P06388',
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
$repoRoot = Split-Path -Parent $partcRoot
Set-Location -LiteralPath $repoRoot
$pythonPath = Join-Path $partcRoot '.venv\Scripts\python.exe'
$captureRoot = (Resolve-Path -LiteralPath $Capture).Path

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
$devices = (& adb devices) -join "`n"
foreach ($serial in @($PhoneSerial, $GlassesSerial)) {
    if ($devices -notmatch [regex]::Escape($serial) + '\s+device') { throw "ADB device $serial is not connected/authorized." }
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
