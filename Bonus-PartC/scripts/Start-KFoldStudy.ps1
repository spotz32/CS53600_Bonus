[CmdletBinding()]
param(
    [Parameter(Mandatory)][string]$Output,
    # Folder of labeled landmark recordings, for example ..\Bonus-PartB\data\raw
    [Parameter(Mandatory)][string]$Data,
    [int]$Jobs = 6,
    # Held-out-session folds = number of development sessions (5 for s02-s06)
    [int]$K = 5
)
$ErrorActionPreference = 'Stop'
$partcRoot = Split-Path -Parent $PSScriptRoot
Set-Location -LiteralPath $partcRoot
$Host.UI.RawUI.WindowTitle = "Part C - 5 seeds x 2 experiments - $(5 * $K * 2) model fits"
$Data = (Resolve-Path -LiteralPath $Data).Path
$pythonPath = Join-Path $partcRoot '.venv\Scripts\python.exe'
Start-Transcript -Path ($Output + '.console.log') -NoClobber
try {
    & $pythonPath -u -m partc.paired_validation --data $Data --output $Output --jobs $Jobs --k $K
    if ($LASTEXITCODE -ne 0) { throw "Study stopped ($LASTEXITCODE). See progress.json, data_audit.json and error.log." }
} finally {
    Stop-Transcript
}
