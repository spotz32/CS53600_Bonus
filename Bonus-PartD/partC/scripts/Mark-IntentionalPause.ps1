[CmdletBinding()]
param([Parameter(Mandatory)][ValidateSet("start", "end")][string]$Kind, [Parameter(Mandatory)][string]$Reason)
$Root = Split-Path -Parent $PSScriptRoot
& (Join-Path $Root ".venv\Scripts\python.exe") -m partc.cli mark-pause --kind $Kind --reason $Reason
