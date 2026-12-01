[CmdletBinding()]
param()
$Root = Split-Path -Parent $PSScriptRoot
& (Join-Path $Root ".venv\Scripts\python.exe") -m partc.cli validate

