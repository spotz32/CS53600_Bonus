[CmdletBinding()]
param(
    [Parameter(Mandatory)][string]$RunId,
    [Parameter(Mandatory)][string]$PhoneIp,
    [Parameter(Mandatory)][string]$Setting,
    [Parameter(Mandatory)][ValidateSet('PAL3.0','phone-hotspot-5G-backhaul','5GHz-WiFi','other')][string]$NetworkType,
    [Parameter(Mandatory)][string]$ActualVideoRoute,
    [string]$PhoneSerial,
    [string]$GlassesSerial,
    [string]$LaptopInterface
)
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$plan = Get-Content -LiteralPath (Join-Path $root 'config\run-plan.json') -Raw | ConvertFrom-Json
$entry = @($plan.runs | Where-Object run_id -eq $RunId)
if ($entry.Count -ne 1) { throw 'Choose a run ID from config/run-plan.json.' }
$entry = $entry[0]
$parameters = @{
    RunId=$RunId; Scenario=$entry.scenario; PhoneIp=$PhoneIp; Setting=$Setting
    NetworkType=$NetworkType; ActualVideoRoute=$ActualVideoRoute
    DurationSeconds=$entry.duration_s; DisruptionMethod=$entry.disruption_method
}
if ($PhoneSerial) { $parameters.PhoneSerial = $PhoneSerial }
if ($GlassesSerial) { $parameters.GlassesSerial = $GlassesSerial }
if ($LaptopInterface) { $parameters.LaptopInterface = $LaptopInterface }
& (Join-Path $PSScriptRoot 'Start-Run.ps1') @parameters
if ($LASTEXITCODE -ne 0) { throw 'Run did not start.' }
Write-Host "Started $RunId for $($entry.duration_s) seconds. No fault is injected automatically." -ForegroundColor Green
Write-Host "Method: $($entry.disruption_method)"
if ($entry.intervention_start_s) {
    Write-Host "At $($entry.intervention_start_s)s: apply the documented disruption and mark its start."
    Write-Host "At $($entry.intervention_end_s)s: restore normal operation and mark its end."
    Write-Host "Use Mark-Disruption.ps1 -Kind start/end -Method $($entry.disruption_method) in a second terminal."
}
Write-Host 'Part A only: no gesture prompts or classifier are required. Keep recognition off.'
Write-Host 'After the run ends, run Stop-Run.ps1 to collect device logs and release the active run.'
