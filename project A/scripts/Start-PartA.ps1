[CmdletBinding()]
param(
    [string]$GlassesSerial = 'YM00DEC8P06371',
    [string]$PhoneSerial = 'c1a1aa06',
    [string]$PhoneIp,
    [string]$GlassesIp,
    [int]$StreamPort = 5000,
    [int]$RelayPort = 8081,
    [ValidateSet(0, 90, 180, 270)]
    [int]$Rotation = 0,
    [ValidateRange(15, 600)]
    [int]$WaitSeconds = 120,
    [switch]$SkipBuild,
    [switch]$BuildOnly,
    [switch]$NoBrowser,
    [switch]$Diagnose
)

$ErrorActionPreference = 'Stop'
$projectRoot = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
$androidSdk = Join-Path $env:LOCALAPPDATA 'Android\Sdk'
$adb = Join-Path $androidSdk 'platform-tools\adb.exe'
$studioJdk = 'C:\Program Files\Android\Android Studio\jbr'
$senderPackage = 'edu.purdue.cs536.smartglass.sender'
$receiverPackage = 'edu.purdue.cs536.smartglass.receiver'
$senderApk = Join-Path $projectRoot 'glass-sender\build\outputs\apk\debug\glass-sender-debug.apk'
$receiverApk = Join-Path $projectRoot 'phone-receiver\build\outputs\apk\debug\phone-receiver-debug.apk'

if (-not (Test-Path -LiteralPath $adb)) {
    throw "adb was not found at $adb. Install Android SDK Platform Tools."
}

function Get-DeviceState {
    param([Parameter(Mandatory)][string]$Serial)

    $line = & $adb devices |
        Where-Object { $_ -match "^$([regex]::Escape($Serial))\s+(\S+)" } |
        Select-Object -First 1
    if (-not $line) {
        return 'missing'
    }
    if ($line -match "^$([regex]::Escape($Serial))\s+(\S+)") {
        return $Matches[1]
    }
    return 'unknown'
}

function Get-WlanIpv4 {
    param([Parameter(Mandatory)][string]$Serial)

    $output = & $adb -s $Serial shell ip -f inet addr show wlan0 2>$null
    $match = [regex]::Match(($output -join "`n"), 'inet\s+(\d{1,3}(?:\.\d{1,3}){3})/')
    if ($match.Success) {
        return $match.Groups[1].Value
    }
    return $null
}

function Test-Ipv4Address {
    param([Parameter(Mandatory)][string]$Address)

    if ($Address -notmatch '^\d{1,3}(?:\.\d{1,3}){3}$') {
        return $false
    }
    foreach ($octet in $Address.Split('.')) {
        if ([int]$octet -gt 255) {
            return $false
        }
    }
    return $Address -ne '0.0.0.0' -and $Address -ne '255.255.255.255'
}

function Wait-ForAuthorization {
    $deadline = (Get-Date).AddSeconds($WaitSeconds)
    $noticeShown = $false
    while ((Get-Date) -lt $deadline) {
        $unauthorized = @(@($PhoneSerial, $GlassesSerial) | Where-Object {
            (Get-DeviceState -Serial $_) -eq 'unauthorized'
        })
        if ($unauthorized.Count -eq 0) {
            return
        }
        if (-not $noticeShown) {
            Write-Host "Unlock and accept 'Allow USB debugging?' on: $($unauthorized -join ', ')" -ForegroundColor Yellow
            Write-Host "Waiting up to $WaitSeconds seconds..." -ForegroundColor Yellow
            $noticeShown = $true
        }
        Start-Sleep -Seconds 2
    }
}

function Wait-ForDevicesReady {
    $deadline = (Get-Date).AddSeconds($WaitSeconds)
    $lastSummary = ''
    while ((Get-Date) -lt $deadline) {
        $phoneState = Get-DeviceState -Serial $PhoneSerial
        $glassesState = Get-DeviceState -Serial $GlassesSerial
        if ($phoneState -eq 'device' -and $glassesState -eq 'device') {
            return $true
        }
        $summary = "Phone=$phoneState; glasses=$glassesState"
        if ($summary -ne $lastSummary) {
            Write-Host "Waiting for devices: $summary" -ForegroundColor Yellow
            if ($phoneState -eq 'unauthorized' -or $glassesState -eq 'unauthorized') {
                Write-Host "Unlock the unauthorized device and accept 'Allow USB debugging?'." -ForegroundColor Yellow
            }
            $lastSummary = $summary
        }
        Start-Sleep -Seconds 2
    }
    return $false
}

function Show-Diagnostics {
    Write-Host '=== Windows USB, MTP, and ADB interfaces ===' -ForegroundColor Cyan
    Get-PnpDevice -PresentOnly -ErrorAction SilentlyContinue |
        Where-Object {
            $_.Class -in @('AndroidUsbDeviceClass', 'WPD', 'USB') -or
            $_.FriendlyName -match 'ADB|Android|INMO|Air2|MTP'
        } |
        Sort-Object Class, FriendlyName |
        Format-Table Status, Class, FriendlyName, InstanceId -AutoSize

    Write-Host '=== ADB transports ===' -ForegroundColor Cyan
    & $adb devices -l
    foreach ($serial in @($GlassesSerial, $PhoneSerial)) {
        $state = Get-DeviceState -Serial $serial
        Write-Host "=== $serial ($state) ===" -ForegroundColor Cyan
        if ($state -ne 'device') {
            continue
        }
        [pscustomobject][ordered]@{
            Manufacturer = (& $adb -s $serial shell getprop ro.product.manufacturer).Trim()
            Model = (& $adb -s $serial shell getprop ro.product.model).Trim()
            Android = (& $adb -s $serial shell getprop ro.build.version.release).Trim()
            ApiLevel = (& $adb -s $serial shell getprop ro.build.version.sdk).Trim()
            Abi = (& $adb -s $serial shell getprop ro.product.cpu.abilist).Trim()
            UsbConfig = (& $adb -s $serial shell getprop sys.usb.config).Trim()
            WifiIpv4 = (Get-WlanIpv4 -Serial $serial)
        } | Format-List
    }
    Write-Host 'MTP/file browsing, an ADB USB interface, its Windows driver, and RSA authorization are separate layers.' -ForegroundColor Yellow
}

function Build-Applications {
    if (-not (Test-Path -LiteralPath (Join-Path $studioJdk 'bin\java.exe'))) {
        throw "Android Studio JDK was not found at $studioJdk"
    }
    $env:JAVA_HOME = $studioJdk
    $env:ANDROID_HOME = $androidSdk
    $env:ANDROID_SDK_ROOT = $androidSdk
    Push-Location $projectRoot
    try {
        & '.\gradlew.bat' clean assembleDebug lint
        if ($LASTEXITCODE -ne 0) {
            throw "Gradle failed with exit code $LASTEXITCODE"
        }
    } finally {
        Pop-Location
    }
    Write-Host 'Build and Android lint succeeded.' -ForegroundColor Green
}

function Install-Apk {
    param(
        [Parameter(Mandatory)][string]$Serial,
        [Parameter(Mandatory)][string]$Apk
    )

    if (-not (Test-Path -LiteralPath $Apk)) {
        throw "APK was not found: $Apk. Run without -SkipBuild."
    }
    & $adb -s $Serial install -r $Apk
    if ($LASTEXITCODE -ne 0) {
        throw "APK installation failed on $Serial"
    }
}

if ($BuildOnly) {
    Build-Applications
    return
}

if ($Diagnose) {
    & $adb start-server | Out-Host
    Show-Diagnostics
    return
}

Write-Host 'Checking ADB devices...' -ForegroundColor Cyan
& $adb start-server | Out-Host
Wait-ForAuthorization

$states = @{
    phone = Get-DeviceState -Serial $PhoneSerial
    glasses = Get-DeviceState -Serial $GlassesSerial
}
if ($states.phone -ne 'device' -or $states.glasses -ne 'device') {
    Write-Warning 'A required device is missing or unavailable. Restarting ADB once.'
    & $adb kill-server | Out-Null
    & $adb start-server | Out-Host
    [void](Wait-ForDevicesReady)
    $states.phone = Get-DeviceState -Serial $PhoneSerial
    $states.glasses = Get-DeviceState -Serial $GlassesSerial
}
if ($states.phone -ne 'device' -or $states.glasses -ne 'device') {
    & $adb devices -l | Out-Host
    throw "Both devices must say 'device'. Phone=$($states.phone); glasses=$($states.glasses). Run this script with -Diagnose for details."
}
Write-Host 'Both devices are authorized.' -ForegroundColor Green

$detectedPhoneIp = Get-WlanIpv4 -Serial $PhoneSerial
if ($PhoneIp) {
    $PhoneIp = $PhoneIp.Trim()
    if (-not (Test-Ipv4Address -Address $PhoneIp)) {
        throw "Invalid -PhoneIp value: $PhoneIp"
    }
    if ($detectedPhoneIp -and $PhoneIp -ne $detectedPhoneIp) {
        Write-Warning "Entered phone IP $PhoneIp differs from detected Wi-Fi IP $detectedPhoneIp. Using the entered value."
    }
} else {
    $PhoneIp = $detectedPhoneIp
}
if (-not $PhoneIp) {
    Write-Warning 'The phone has no Wi-Fi IPv4 address.'
    Write-Host 'Connect the phone to the SAME Wi-Fi/hotspot as the Air2.' -ForegroundColor Yellow
    & $adb -s $PhoneSerial shell svc wifi enable | Out-Null
    & $adb -s $PhoneSerial shell input keyevent KEYCODE_WAKEUP | Out-Null
    & $adb -s $PhoneSerial shell wm dismiss-keyguard | Out-Null
    & $adb -s $PhoneSerial shell am start -a android.settings.WIFI_SETTINGS | Out-Host
    $deadline = (Get-Date).AddSeconds($WaitSeconds)
    while (-not $PhoneIp -and (Get-Date) -lt $deadline) {
        Start-Sleep -Seconds 3
        $PhoneIp = Get-WlanIpv4 -Serial $PhoneSerial
    }
}
if (-not $PhoneIp) {
    throw "The phone did not obtain a Wi-Fi address within $WaitSeconds seconds."
}

$detectedGlassesIp = Get-WlanIpv4 -Serial $GlassesSerial
if ($GlassesIp) {
    $GlassesIp = $GlassesIp.Trim()
    if (-not (Test-Ipv4Address -Address $GlassesIp)) {
        throw "Invalid -GlassesIp value: $GlassesIp"
    }
    if ($detectedGlassesIp -and $GlassesIp -ne $detectedGlassesIp) {
        Write-Warning "Entered glasses IP $GlassesIp differs from detected Wi-Fi IP $detectedGlassesIp. Using the entered value for display/verification."
    }
} else {
    $GlassesIp = $detectedGlassesIp
}
Write-Host '=== Wi-Fi connection information ===' -ForegroundColor Cyan
Write-Host "Phone:   $PhoneIp"
Write-Host "Glasses: $(if ($GlassesIp) { $GlassesIp } else { 'not connected' })"
Write-Host "Stream:  Air2 -> ${PhoneIp}:$StreamPort"
Write-Host "Laptop:  http://${PhoneIp}:$RelayPort/"
if (-not $GlassesIp) {
    throw 'The Air2 has no Wi-Fi address. Connect it to the same network as the phone and rerun.'
}

if (-not $SkipBuild) {
    Write-Host 'Building both Android applications...' -ForegroundColor Cyan
    Build-Applications
}

& $adb -s $GlassesSerial logcat -c
& $adb -s $PhoneSerial logcat -c

Write-Host 'Installing and starting the phone receiver...' -ForegroundColor Cyan
Install-Apk -Serial $PhoneSerial -Apk $receiverApk
& $adb -s $PhoneSerial shell am force-stop $receiverPackage
& $adb -s $PhoneSerial shell input keyevent KEYCODE_WAKEUP | Out-Null
& $adb -s $PhoneSerial shell wm dismiss-keyguard | Out-Null
& $adb -s $PhoneSerial shell am start -n "$receiverPackage/.MainActivity" `
    --ei stream_port $StreamPort --ei relay_port $RelayPort --ez auto_start true
if ($LASTEXITCODE -ne 0) {
    throw 'Could not launch the phone receiver.'
}
Start-Sleep -Seconds 2

Write-Host 'Installing and starting the Air2 sender...' -ForegroundColor Cyan
Install-Apk -Serial $GlassesSerial -Apk $senderApk
& $adb -s $GlassesSerial shell pm grant $senderPackage android.permission.CAMERA 2>$null
& $adb -s $GlassesSerial shell am force-stop $senderPackage
& $adb -s $GlassesSerial shell am start -n "$senderPackage/.MainActivity" `
    --es host $PhoneIp --ei port $StreamPort --ei rotation $Rotation --ez auto_start true
if ($LASTEXITCODE -ne 0) {
    throw 'Could not launch the Air2 sender.'
}

$relayUrl = "http://${PhoneIp}:$RelayPort/"
if (-not $NoBrowser) {
    Start-Sleep -Seconds 2
    Start-Process $relayUrl
}

Write-Host 'Waiting up to 20 seconds for a camera frame...' -ForegroundColor Cyan
$frameSeen = $false
for ($attempt = 0; $attempt -lt 10; $attempt++) {
    Start-Sleep -Seconds 2
    $receiverLog = & $adb -s $PhoneSerial logcat -d -s 'CS536Receiver:I' '*:S'
    if ($receiverLog -match 'FRAME_RECEIVED') {
        $frameSeen = $true
        break
    }
}

if ($frameSeen) {
    Write-Host 'SUCCESS: the phone is receiving real Air2 camera frames.' -ForegroundColor Green
} else {
    Write-Warning 'No frame was confirmed. Keep the phone unlocked and check for Wi-Fi client isolation.'
    Write-Host '=== Sender log ===' -ForegroundColor Yellow
    & $adb -s $GlassesSerial logcat -d -s 'CS536Sender:I' '*:S' | Select-Object -Last 12
    Write-Host '=== Receiver log ===' -ForegroundColor Yellow
    & $adb -s $PhoneSerial logcat -d -s 'CS536Receiver:I' '*:S' | Select-Object -Last 12
}

try {
    $status = Invoke-RestMethod -Uri "${relayUrl}status" -TimeoutSec 5
    Write-Host "Laptop relay: $($status | ConvertTo-Json -Compress)" -ForegroundColor Green
} catch {
    Write-Warning "The laptop could not reach ${relayUrl}status. Check client isolation, VPN, and phone lock state."
}

Write-Host "Laptop display: $relayUrl" -ForegroundColor Cyan
Write-Host 'The elapsed timer continues until you press Stop or close the apps.' -ForegroundColor Cyan

