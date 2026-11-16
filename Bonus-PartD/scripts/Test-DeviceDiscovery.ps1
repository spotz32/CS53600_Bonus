$ErrorActionPreference = 'Stop'

# Load only the discovery functions: never build, install, or launch apps in tests.
$launcher = Join-Path $PSScriptRoot 'Start-PartA.ps1'
$parseErrors = $null
$tokens = $null
$ast = [System.Management.Automation.Language.Parser]::ParseFile($launcher, [ref]$tokens, [ref]$parseErrors)
if ($parseErrors.Count) { throw ($parseErrors | Out-String) }
foreach ($name in @('Get-AdbDevices', 'Resolve-DeviceSelection')) {
    $definition = $ast.FindAll({
        param($node)
        $node -is [System.Management.Automation.Language.FunctionDefinitionAst]
    }, $true) | Where-Object Name -eq $name
    Invoke-Expression $definition.Extent.Text
}

function Assert-True($Condition, $Message) {
    if (-not $Condition) { throw $Message }
}
function Assert-Throws($Action, $Pattern) {
    try { & $Action } catch {
        if ($_.Exception.Message -like $Pattern) { return }
        throw
    }
    throw "Expected error: $Pattern"
}
function Invoke-FixtureAdb {
    $global:LASTEXITCODE = 0
    $script:fixtureLines
}
$adb = 'Invoke-FixtureAdb'
$script:fixtureLines = @(
    'List of devices attached',
    'NEW_PHONE device product:redfin model:Pixel_5 device:redfin transport_id:1',
    'NEW_AIR device product:ima02_air2fu model:Air2 device:ima02_air2 transport_id:6',
    'emulator-5554 device product:sdk_gphone64_x86_64 model:sdk_gphone64_x86_64',
    'LOCKED unauthorized transport_id:9',
    'DISCONNECTED offline transport_id:10',
    ''
)
$devices = @(Get-AdbDevices)
Assert-True ($devices.Count -eq 5) 'ADB inventory parsing failed.'
$result = Resolve-DeviceSelection -Devices $devices
Assert-True ($result.Ready -and $result.GlassesSerial -eq 'NEW_AIR' -and $result.PhoneSerial -eq 'NEW_PHONE') 'Automatic roles or emulator/unauthorized filtering failed.'

$devices[0].Serial = 'REPLACEMENT_PHONE'
$devices[1].Serial = 'REPLACEMENT_AIR'
$result = Resolve-DeviceSelection -Devices $devices
Assert-True ($result.Ready -and $result.PhoneSerial -eq 'REPLACEMENT_PHONE' -and $result.GlassesSerial -eq 'REPLACEMENT_AIR') 'Replacement serial discovery failed.'
Assert-True (-not (Resolve-DeviceSelection -Devices @()).Ready) 'Empty inventory should wait.'
Assert-True (-not (Resolve-DeviceSelection -Devices @($devices[0])).Ready) 'Missing glasses should wait.'
Assert-True (-not (Resolve-DeviceSelection -Devices @($devices[1])).Ready) 'Missing phone should wait.'
$devices[1].State = 'unauthorized'
Assert-True (-not (Resolve-DeviceSelection -Devices $devices).Ready) 'Unauthorized glasses should wait.'
$devices[1].State = 'device'

$extraPhone = [pscustomobject]@{ Serial = 'SECOND_PHONE'; State = 'device'; IsGlasses = $false; IsEmulator = $false }
$extraAir = [pscustomobject]@{ Serial = 'SECOND_AIR'; State = 'device'; IsGlasses = $true; IsEmulator = $false }
Assert-Throws { Resolve-DeviceSelection -Devices ($devices + $extraPhone) } '*Specify -PhoneSerial*'
Assert-Throws { Resolve-DeviceSelection -Devices ($devices + $extraAir) } '*Specify -GlassesSerial*'
$result = Resolve-DeviceSelection -Devices ($devices + $extraPhone) -RequestedPhone 'SECOND_PHONE'
Assert-True ($result.Ready -and $result.PhoneSerial -eq 'SECOND_PHONE') 'Phone override failed.'
$result = Resolve-DeviceSelection -Devices ($devices + $extraAir) -RequestedGlasses 'SECOND_AIR'
Assert-True ($result.Ready -and $result.GlassesSerial -eq 'SECOND_AIR') 'Glasses override failed.'
Assert-Throws { Resolve-DeviceSelection -Devices $devices -RequestedGlasses 'SAME' -RequestedPhone 'SAME' } '*different serial*'
Assert-True (-not (Resolve-DeviceSelection -Devices $devices -RequestedPhone 'ABSENT').Ready) 'Missing explicit serial should wait.'
$devices[1].IsGlasses = $false
$result = Resolve-DeviceSelection -Devices $devices -RequestedGlasses 'REPLACEMENT_AIR'
Assert-True ($result.Ready -and $result.PhoneSerial -eq 'REPLACEMENT_PHONE') 'Unrecognized glasses override failed.'
Write-Host 'Device discovery tests passed.' -ForegroundColor Green
