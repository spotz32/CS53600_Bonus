[CmdletBinding()]
param([double]$TimeoutSeconds = 20)
$Root = Split-Path -Parent $PSScriptRoot
& (Join-Path $Root ".venv\Scripts\python.exe") -m partc.cli stop --timeout $TimeoutSeconds

