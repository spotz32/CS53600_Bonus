[CmdletBinding()]
param([string]$RunId)
$Root = Split-Path -Parent $PSScriptRoot
$Arguments = @("-m", "partc.cli", "collect")
if ($RunId) { $Arguments += @("--run-id", $RunId) }
& (Join-Path $Root ".venv\Scripts\python.exe") @Arguments

