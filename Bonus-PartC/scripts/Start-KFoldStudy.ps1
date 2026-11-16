[CmdletBinding()]
param(
    [Parameter(Mandatory)][string]$Output,
    [int]$Jobs = 6
)
$ErrorActionPreference = 'Stop'
$partcRoot = Split-Path -Parent $PSScriptRoot
$repoRoot = Split-Path -Parent $partcRoot
Set-Location -LiteralPath $repoRoot
$Host.UI.RawUI.WindowTitle = 'Part C - 5 seeds x 2 experiments - 40 model fits'
$pythonPath = Join-Path $partcRoot '.venv\Scripts\python.exe'
Start-Transcript -Path ($Output + '.console.log') -NoClobber
try {
    & $pythonPath -u -m partc.paired_validation --data (Join-Path $repoRoot 'project B\data\raw') --output $Output --jobs $Jobs
    if ($LASTEXITCODE -ne 0) { throw "Study stopped ($LASTEXITCODE). See progress.json, data_audit.json and error.log." }
} finally {
    Stop-Transcript
}
