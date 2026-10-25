[CmdletBinding()]
param()

$ErrorActionPreference = 'Stop'
$partAAdb = Join-Path $env:LOCALAPPDATA 'Android\Sdk\platform-tools\adb.exe'
if (-not (Test-Path -LiteralPath $partAAdb)) {
    throw "adb not found at $partAAdb"
}

Write-Host '=== Windows USB/MTP/ADB interfaces ===' -ForegroundColor Cyan
Get-PnpDevice -PresentOnly -ErrorAction SilentlyContinue |
    Where-Object {
        $_.Class -in @('AndroidUsbDeviceClass', 'WPD', 'USB') -or
        $_.FriendlyName -match 'ADB|Android|INMO|Air2|MTP'
    } |
    Sort-Object Class, FriendlyName |
    Format-Table Status, Class, FriendlyName, InstanceId -AutoSize

Write-Host '=== adb transport list ===' -ForegroundColor Cyan
& $partAAdb kill-server
& $partAAdb start-server
$partADeviceOutput = & $partAAdb devices -l
$partADeviceOutput

$partASerials = & $partAAdb devices |
    Select-Object -Skip 1 |
    Where-Object { $_ -match '^([^\s]+)\s+device$' } |
    ForEach-Object { ($_ -split '\s+')[0] }

foreach ($partASerial in $partASerials) {
    Write-Host "=== $partASerial ===" -ForegroundColor Cyan
    $partAProperties = [ordered]@{
        Manufacturer = (& $partAAdb -s $partASerial shell getprop ro.product.manufacturer).Trim()
        Model = (& $partAAdb -s $partASerial shell getprop ro.product.model).Trim()
        Android = (& $partAAdb -s $partASerial shell getprop ro.build.version.release).Trim()
        ApiLevel = (& $partAAdb -s $partASerial shell getprop ro.build.version.sdk).Trim()
        Abi = (& $partAAdb -s $partASerial shell getprop ro.product.cpu.abilist).Trim()
        UsbConfig = (& $partAAdb -s $partASerial shell getprop sys.usb.config).Trim()
    }
    [pscustomobject]$partAProperties | Format-List

    Write-Host 'Advertised AVC/H.264 codec lines (diagnostic only; Part A baseline uses JPEG):'
    & $partAAdb -s $partASerial shell dumpsys media.codec 2>$null |
        Select-String -Pattern 'video/avc|OMX\.|c2\.' |
        Select-Object -First 30
}

if (-not $partASerials) {
    Write-Warning 'No authorized ADB devices are available.'
    Write-Host 'A Windows Portable Device/MTP entry only provides file transfer.'
    Write-Host 'An ADB interface must exist before drivers or RSA authorization can affect adb devices.'
}

