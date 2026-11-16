[CmdletBinding()]
param([double]$StallThresholdMs = 500, [double]$MaxClockUncertaintyMs = 25)
$Root = Split-Path -Parent $PSScriptRoot
& (Join-Path $Root ".venv\Scripts\python.exe") -m partc.cli analyze --stall-threshold-ms $StallThresholdMs --max-clock-uncertainty-ms $MaxClockUncertaintyMs

