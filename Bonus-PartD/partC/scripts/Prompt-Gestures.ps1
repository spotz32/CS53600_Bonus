[CmdletBinding()]
param([string]$RunId, [int]$Repeats = 1, [double]$HoldSeconds = 4, [double]$TransitionSeconds = 2, [int]$Seed = 536)
$Root = Split-Path -Parent $PSScriptRoot
$Arguments = @("-m", "partc.cli", "prompt", "--repeats", $Repeats, "--hold", $HoldSeconds, "--transition", $TransitionSeconds, "--seed", $Seed)
if ($RunId) { $Arguments += @("--run-id", $RunId) }
& (Join-Path $Root ".venv\Scripts\python.exe") @Arguments

