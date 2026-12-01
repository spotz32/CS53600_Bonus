[CmdletBinding()]
param(
    [Parameter(Mandatory)][string]$RunId,
    [Parameter(Mandatory)][string]$Scenario,
    [Parameter(Mandatory)][string]$Setting,
    [Parameter(Mandatory)]
    [ValidateSet("PAL3.0", "phone-hotspot-5G-backhaul", "5GHz-WiFi", "other")]
    [string]$NetworkType,
    [Parameter(Mandatory)][string]$ActualVideoRoute,
    [Parameter(Mandatory)][string]$PhoneIp,
    [ValidateRange(30, 1800)][int]$DurationSeconds = 210,
    [int]$RelayPort = 8081,
    [string]$PartBUrl = "http://127.0.0.1:8000",
    [string]$PhoneSerial,
    [string]$GlassesSerial,
    [ValidateSet('none', 'phone', 'laptop')][string]$RecognitionRuntime = 'none',
    [string]$DisruptionMethod = 'none',
    [string]$LaptopInterface,
    [string]$Notes = ""
)

$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
$Python = Join-Path $Root ".venv\Scripts\python.exe"
if (-not (Test-Path -LiteralPath $Python)) { throw "Run Setup-PartC.ps1 first." }
$Arguments = @(
    "-m", "partc.cli", "start", "--run-id", $RunId, "--scenario", $Scenario,
    "--setting", $Setting, "--network-type", $NetworkType,
    "--actual-video-route", $ActualVideoRoute, "--duration", $DurationSeconds,
    "--phone-ip", $PhoneIp, "--relay-port", $RelayPort, "--partb-url", $PartBUrl,
    '--recognition-runtime', $RecognitionRuntime, '--disruption-method', $DisruptionMethod,
    "--notes", $Notes
)
if ($PhoneSerial) { $Arguments += @('--phone-serial', $PhoneSerial) }
if ($GlassesSerial) { $Arguments += @('--glasses-serial', $GlassesSerial) }
if ($LaptopInterface) { $Arguments += @("--laptop-interface", $LaptopInterface) }
& $Python @Arguments

