[CmdletBinding()]
param(
    [Parameter(Mandatory)][ValidateSet('start','end')][string]$Kind,
    [Parameter(Mandatory)][string]$Method,
    [string]$Notes = ''
)
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$arguments = @('-m','partc.cli','mark-disruption','--kind',$Kind,'--method',$Method)
if ($Notes) { $arguments += @('--notes',$Notes) }
& (Join-Path $root '.venv\Scripts\python.exe') @arguments
