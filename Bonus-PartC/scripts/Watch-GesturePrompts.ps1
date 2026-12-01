[CmdletBinding()]
param(
    [Parameter(Mandatory)][string]$Capture,
    [int]$WaitMinutes = 5
)

$ErrorActionPreference = 'Stop'
$partcRoot = Split-Path -Parent $PSScriptRoot
# Part C keeps its environment in .venv; Part D embeds this harness in partC\ and
# keeps the environment one level up.
$python = Join-Path $partcRoot '.venv\Scripts\python.exe'
if (-not (Test-Path -LiteralPath $python)) {
    $python = Join-Path (Split-Path -Parent $partcRoot) '.venv\Scripts\python.exe'
}
$env:PYTHONPATH = Join-Path $partcRoot 'src'
$captureRoot = (Resolve-Path -LiteralPath $Capture).Path
$activeRun = Join-Path $captureRoot 'state\active_run.json'
$Host.UI.RawUI.WindowTitle = "Gesture prompts - $captureRoot"

Write-Host "Waiting for the gesture capture to start: $captureRoot" -ForegroundColor Cyan
$deadline = (Get-Date).AddMinutes($WaitMinutes)
while (-not (Test-Path -LiteralPath $activeRun)) {
    if ((Get-Date) -gt $deadline) { throw "No active run appeared within $WaitMinutes minutes." }
    Start-Sleep -Milliseconds 500
}

$runId = (Get-Content -LiteralPath $activeRun -Raw | ConvertFrom-Json).run_id
Write-Host "Starting verified prompts for $runId" -ForegroundColor Green
& $python -m partc.sessions prompt --root $captureRoot
if ($LASTEXITCODE -ne 0) { throw "Gesture prompts failed with exit code $LASTEXITCODE." }
Write-Host 'Gesture prompt sequence finished. You may close this window.' -ForegroundColor Green
