[CmdletBinding()]
param(
    [Parameter(Mandatory)]
    [ValidateSet('sender', 'receiver')]
    [string]$Role,

    [Parameter(Mandatory)]
    [string]$Serial,

    [string]$PhoneHost,
    [int]$StreamPort = 5000,
    [int]$RelayPort = 8081,
    [ValidateSet(0, 90, 180, 270)]
    [int]$Rotation = 0,
    [switch]$NoBuild,
    [switch]$LaunchOnly,
    [switch]$NoAutoStart,
    [switch]$Run90SecondTest
)

$ErrorActionPreference = 'Stop'
$partAProjectRoot = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
$partAAdb = Join-Path $env:LOCALAPPDATA 'Android\Sdk\platform-tools\adb.exe'
if (-not (Test-Path -LiteralPath $partAAdb)) {
    throw "adb not found at $partAAdb"
}

$partADeviceLine = & $partAAdb devices | Where-Object { $_ -match "^$([regex]::Escape($Serial))\s+device$" }
if (-not $partADeviceLine) {
    throw "Authorized ADB device '$Serial' was not found. Run: adb devices -l"
}

if (-not $NoBuild -and -not $LaunchOnly) {
    & (Join-Path $PSScriptRoot 'Build-PartA.ps1') -SkipLint
}

if ($Role -eq 'sender') {
    $partAApk = Join-Path $partAProjectRoot 'glass-sender\build\outputs\apk\debug\glass-sender-debug.apk'
    $partAPackage = 'edu.purdue.cs536.smartglass.sender'
    $partAComponent = "$partAPackage/.MainActivity"
} else {
    $partAApk = Join-Path $partAProjectRoot 'phone-receiver\build\outputs\apk\debug\phone-receiver-debug.apk'
    $partAPackage = 'edu.purdue.cs536.smartglass.receiver'
    $partAComponent = "$partAPackage/.MainActivity"
}

if (-not $LaunchOnly) {
    if (-not (Test-Path -LiteralPath $partAApk)) {
        throw "APK not found: $partAApk"
    }
    & $partAAdb -s $Serial install -r $partAApk
    if ($LASTEXITCODE -ne 0) {
        throw "APK installation failed on $Serial"
    }
}

if ($Role -eq 'sender') {
    & $partAAdb -s $Serial shell pm grant $partAPackage android.permission.CAMERA 2>$null
    $partALaunchArguments = @('-s', $Serial, 'shell', 'am', 'start', '-n', $partAComponent)
    if ($PhoneHost) {
        $partALaunchArguments += @('--es', 'host', $PhoneHost)
    }
    $partALaunchArguments += @('--ei', 'port', $StreamPort, '--ei', 'rotation', $Rotation)
    if (-not $NoAutoStart -and $PhoneHost) {
        $partALaunchArguments += @('--ez', 'auto_start', 'true')
    }
} else {
    $partALaunchArguments = @(
        '-s', $Serial, 'shell', 'am', 'start', '-n', $partAComponent,
        '--ei', 'stream_port', $StreamPort,
        '--ei', 'relay_port', $RelayPort
    )
    if (-not $NoAutoStart) {
        $partALaunchArguments += @('--ez', 'auto_start', 'true')
    }
    if ($Run90SecondTest) {
        $partALaunchArguments += @('--ez', 'test_90s', 'true')
    }
}

& $partAAdb @partALaunchArguments
if ($LASTEXITCODE -ne 0) {
    throw "Could not launch $Role on $Serial"
}
Write-Host "Launched $Role on $Serial" -ForegroundColor Green

