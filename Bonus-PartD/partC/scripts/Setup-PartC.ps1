[CmdletBinding()]
param([string]$Python = "py")

$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
$VenvPython = Join-Path $Root ".venv\Scripts\python.exe"
if (-not (Test-Path -LiteralPath $VenvPython)) {
    & $Python -3.11 -m venv (Join-Path $Root ".venv")
}
& $VenvPython -m pip install --upgrade pip
& $VenvPython -m pip install -e "${Root}[dev]"
& $VenvPython -m pip check

