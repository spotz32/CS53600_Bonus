[CmdletBinding()]
param(
    [ValidateSet('prepare','run','analyze','prompt')][string]$Action = 'prepare',
    [Parameter(Mandatory)][string]$Capture,
    [string]$Setting,
    [string]$Network,
    [string]$Route,
    [string]$Scenario,
    [int]$Repeats = 1,
    [int]$Seed = 536,
    [double]$Duration = 210,
    [string]$PhoneIp,
    [string]$PhoneSerial,
    [string]$GlassesSerial,
    [string]$Interface
)
$ErrorActionPreference = 'Stop'
$partcRoot = Split-Path -Parent $PSScriptRoot
$pythonPath = Join-Path $partcRoot '.venv\Scripts\python.exe'
$arguments = @('-m','partc.sessions',$Action,'--root',$Capture)
if ($Action -eq 'prepare') {
    if (-not ($Setting -and $Network -and $Route -and $Scenario)) {
        throw 'Preparation requires actual Setting, Network, Route and Scenario descriptions.'
    }
    $arguments += @('--setting',$Setting,'--network',$Network,'--route',$Route,'--scenario',$Scenario,
                    '--repeats',$Repeats,'--seed',$Seed,'--duration',$Duration)
}
if ($Action -eq 'run') {
    if (-not $PhoneIp) { throw 'Run requires PhoneIp.' }
    $arguments += @('--phone-ip',$PhoneIp)
    if ($PhoneSerial) { $arguments += @('--phone-serial',$PhoneSerial) }
    if ($GlassesSerial) { $arguments += @('--glasses-serial',$GlassesSerial) }
    if ($Interface) { $arguments += @('--interface',$Interface) }
}
& $pythonPath @arguments
if ($LASTEXITCODE -ne 0) { throw "Session command failed ($LASTEXITCODE). Existing traces were preserved." }
