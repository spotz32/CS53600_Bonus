[CmdletBinding()]
param(
    [Parameter(Mandatory)][string]$PhoneIp,
    [string]$Capture = './data/capture 3 partD',
    [string]$Baseline = './data/capture 1',
    [string]$PhoneSerial = '15311FDD4000DA',
    [string]$GlassesSerial = 'YM00DEC8P06388',
    [string]$Interface,
    [switch]$Full,
    # Overrides the default run list (e.g. the 3-run v2 check).
    [string[]]$RunIds,
    # Label for this build in reports, plus an optional earlier Part D capture to compare against.
    [string]$Label = 'PartD',
    [string]$Previous,
    [string]$ExpectVariant
)
# Small matched replay of capture 1 (Part A) on the Part D build.
# The capture was prepared with capture 1's seed, so every run_id below has the
# identical fault schedule as its Part A counterpart. Inference is off (as in the
# baseline runs used) and no gesture prompts are needed: capture 1 had none.
#
# Default (9 runs x 210 s, ~36 min) targets exactly what Part D changed:
#   normal x3          -> frame rate (10 -> 30 FPS), pacing, stalls
#   wifi-glasses x2    -> half-open socket / sender hang (Part A: 0 of 24 outages recovered)
#   wifi-phone x2      -> reconnect backoff (Part A: ~10.4 s recovery)
#   wifi-both x2       -> both together (Part A: ~10.7 s recovery)
# -Full runs all 20 inference-off normal + Wi-Fi slots (~80 min).
$ErrorActionPreference = 'Stop'
$repoRoot = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
Set-Location -LiteralPath $repoRoot
$pythonPath = Join-Path $repoRoot 'Bonus-PartC\.venv\Scripts\python.exe'
$captureRoot = (Resolve-Path -LiteralPath $Capture).Path

$defaultRunIds = @(
    'r01-normal-01-none', 'r01-normal-02-none', 'r01-normal-03-none',
    'r01-wifi-01-none', 'r01-wifi-04-none',   # glasses Wi-Fi off 3 x 5 s
    'r01-wifi-02-none', 'r01-wifi-05-none',   # phone Wi-Fi off 3 x 5 s
    'r01-wifi-03-none', 'r01-wifi-06-none'    # both off 3 x 5 s
)
$runIds = if ($RunIds) { $RunIds } else { $defaultRunIds }

# Preflight: nothing below touches the devices except read-only checks.
if (-not (Test-Path -LiteralPath (Join-Path $captureRoot 'session.json'))) { throw "No session.json in $captureRoot." }
$study = Get-CimInstance Win32_Process -Filter "Name='python.exe'" | Where-Object { $_.CommandLine -match 'partc\.paired_validation' }
if ($study) { throw 'The k-fold phone benchmark is still running; wait for it to finish (it uses the phone).' }
$devices = (& adb devices) -join "`n"
foreach ($serial in @($PhoneSerial, $GlassesSerial)) {
    if ($devices -notmatch [regex]::Escape($serial) + '\s+device') { throw "ADB device $serial is not connected/authorized." }
}
try {
    $status = Invoke-RestMethod -TimeoutSec 5 -Uri "http://${PhoneIp}:8081/status"
} catch {
    throw "Phone relay at http://${PhoneIp}:8081/status is unreachable. Start the Part D apps first (Bonus-PartD/scripts/Start-PartD.ps1 -NoRecognition)."
}
if ($status.build -ne 'PartD') {
    throw "Phone reports build '$($status.build)', not PartD. Install the Part D APKs with Bonus-PartD/scripts/Start-PartD.ps1."
}
Write-Host "Phone is running Part D (protocol $($status.protocolVersion)). A Part A sender would be rejected, so frames flowing confirms the glasses too." -ForegroundColor Green

$Host.UI.RawUI.WindowTitle = 'Part D replay of capture 1'
$arguments = @('-u','-m','partc.sessions','run','--root',$captureRoot,'--phone-ip',$PhoneIp,
               '--phone-serial',$PhoneSerial,'--glasses-serial',$GlassesSerial)
if ($Full) { $arguments += @('--conditions','normal','wifi','--runtimes','none') }
else       { $arguments += @('--run-ids') + $runIds }
if ($Interface) { $arguments += @('--interface',$Interface) }

Start-Transcript -Path (Join-Path $captureRoot ('replay-' + (Get-Date -Format 'yyyyMMdd-HHmmss') + '.console.log'))
try {
    Push-Location (Join-Path $repoRoot 'Bonus-PartC')
    try { & $pythonPath @arguments } finally { Pop-Location }
    if ($LASTEXITCODE -ne 0) { throw "Session stopped ($LASTEXITCODE). Completed runs are kept; re-running skips them." }
    $compare = Join-Path $PSScriptRoot 'compare_partd.py'
    $extra = @(); if ($ExpectVariant) { $extra = @('--expect-variant', $ExpectVariant) }
    & $pythonPath $compare --baseline $Baseline --partd $captureRoot --labels PartA $Label @extra
    if ($LASTEXITCODE -ne 0) { throw "Comparison with $Baseline failed ($LASTEXITCODE)." }
    if ($Previous) {
        & $pythonPath $compare --baseline $Previous --partd $captureRoot --labels PartD $Label @extra
        if ($LASTEXITCODE -ne 0) { throw "Comparison with $Previous failed ($LASTEXITCODE)." }
    }
    Write-Host "Done. See the REPORT.md files under $captureRoot\processed\" -ForegroundColor Green
} finally {
    Stop-Transcript
}
