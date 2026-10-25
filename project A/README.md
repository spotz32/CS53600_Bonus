# CS 536 Bonus Project — Part A

This folder contains the complete Part A implementation for streaming the INMO Air 2 camera to an Android phone and relaying the received stream to a laptop.

## Requirements and implementation choices

The assignment requires:

1. live video originating from the smart-glasses camera;
2. playback in an Android application on a smartphone;
3. display on a connected laptop;
4. a continuous run longer than one minute; and
5. a working classroom demonstration.

This implementation chooses the following baseline:

```text
INMO Air 2 camera ID 0
        │ NV21 preview frames
        ▼
glass-sender app
        │ JPEG frames over one TCP connection (default port 5000)
        ▼
phone-receiver app
        ├── Android ImageView playback
        └── HTTP/MJPEG relay (default port 8081)
                    ▼
               laptop browser
```

The browser relay creates an actual glasses → phone → laptop data path. Mirroring the phone with Android Studio is also possible, but it is only a proposed interpretation of the laptop-display requirement and is not required by this implementation.

The baseline intentionally uses no native libraries, cloud services, or external runtime dependencies. INMO's public Air 2 documentation recommends Android's legacy `Camera.open(0)` for the RGB camera, so the sender uses camera ID `0` despite the API being deprecated on general-purpose Android devices. Frames are JPEG encoded with Android platform APIs. This avoids assuming that a particular H.264 encoder works on the customized Air 2 firmware. H.264/WebRTC can be evaluated later as an enhancement; it is not required to establish Part A functionality.

## Verified development environment

The following was read through ADB on October 25, 2026:

| Device | Android | API | ABI | ADB serial |
|---|---:|---:|---|---|
| INMO Air 2 | 9 | 28 | `armeabi-v7a, armeabi` | `YM00DEC8P06371` |
| OnePlus CPH2611 | 14 | 34 | `arm64-v8a, armeabi-v7a, armeabi` | `c1a1aa06` |

The reported glasses firmware is `IMOS BU_V2/0.065`.

Both applications and Android lint have built successfully on the laptop. The final debug APKs were installed on both devices; logs confirmed that Air 2 camera ID 0 opened at 640x480 and that the phone receiver listened successfully on TCP 5000 and HTTP 8081. End-to-end network streaming, phone playback, browser playback, and the 90-second test remain unverified because the phone was not associated with a Wi-Fi network during the final check. Do not treat a successful build or camera-open event as proof of a successful stream.

At that check, the Air 2 was `192.168.137.168/24` and the laptop hotspot interface was `192.168.137.1/24`; the phone had no non-loopback IPv4 address. Connect the phone to the same Windows hotspot before attempting the remaining test.

Port 8080 was already occupied by another service on the verified OnePlus, so this project uses 8081 as its default laptop-relay port. A temporary Air 2-to-laptop sender diagnostic reached `CONNECTING` but timed out at the Windows hotspot host; this did not test the required Air 2-to-phone route and is not counted as an end-to-end result.

## Folder structure

```text
project A/
├── glass-sender/       Air 2 camera capture and TCP sender
├── phone-receiver/     Phone playback and laptop MJPEG relay
├── stream-common/      Shared, versioned frame protocol
├── scripts/            Windows build, install, diagnostics, and test scripts
├── docs/               Protocol and ADB troubleshooting notes
├── gradle/             Gradle wrapper files
├── build.gradle.kts
├── settings.gradle.kts
└── README.md
```

`project A` is part of the existing Git repository. Do not run `git init` inside it.

## Prerequisites

- Android Studio with its bundled JDK
- Android SDK Platform Tools
- installed Android SDK platform 37
- authorized ADB access to the phone and glasses for direct deployment
- a private local network shared by the glasses, phone, and laptop

The apps support Android API 26 and newer. The verified Air 2 is API 28 and the verified phone is API 34.

## Build on Windows

From the repository root, the recommended command is:

```powershell
& ".\project A\scripts\Build-PartA.ps1"
```

Or run Gradle directly while accounting for the space in the directory name:

```powershell
Push-Location ".\project A"
$env:JAVA_HOME = "C:\Program Files\Android\Android Studio\jbr"
$env:ANDROID_HOME = "$env:LOCALAPPDATA\Android\Sdk"
$env:ANDROID_SDK_ROOT = $env:ANDROID_HOME
.\gradlew.bat clean assembleDebug lint
Pop-Location
```

Expected APKs:

```text
project A\glass-sender\build\outputs\apk\debug\glass-sender-debug.apk
project A\phone-receiver\build\outputs\apk\debug\phone-receiver-debug.apk
```

## One-command launcher

With the phone and Air 2 connected by USB, run this from any PowerShell location:

```powershell
& "C:\Users\gmato\Desktop\CS53600\Bonus\project A\scripts\Start-PartA.ps1"
```

The launcher checks both ADB devices, restarts ADB once if necessary, waits while you connect the phone to the same Wi-Fi/hotspot as the glasses, discovers the phone address, builds and installs both applications, starts them in the correct order, opens the laptop stream, and checks the logs for a real received frame. It cannot select a protected Wi-Fi network or reconnect a missing USB device without your physical input.

After ordinary streaming works, run the graded 90-second test with:

```powershell
& "C:\Users\gmato\Desktop\CS53600\Bonus\project A\scripts\Start-PartA.ps1" `
    -SkipBuild `
    -Run90SecondTest
```

## Diagnose connected devices

```powershell
& ".\project A\scripts\Diagnose-Devices.ps1"
```

This reports Windows USB/MTP/ADB interfaces, ADB authorization, Android versions, ABIs, USB configuration, and advertised AVC codec lines. Codec output is diagnostic only; the JPEG baseline does not depend on it.

## Local-network setup

All three devices must be able to make peer-to-peer connections.

Recommended classroom setup:

1. Enable the phone hotspot.
2. Connect the Air 2 and laptop to that hotspot.
3. Open the phone receiver. It lists each local IPv4 address as `interface=address`.
4. Choose the address reachable from both the glasses and laptop.

Home Wi-Fi or a small travel router also works. Campus and enterprise Wi-Fi networks often isolate wireless clients. Symptoms include successful internet access on every device but `Connection refused` or timeouts between devices. If PAL3.0 blocks peer connections, use a personal hotspot/travel router for the demonstration and record client isolation as an observed network condition rather than changing random app settings.

Windows Firewall may prompt when the laptop opens the phone relay. The HTTP server runs on the phone, so normally no inbound Windows firewall rule is needed. A VPN on the phone or laptop can route local traffic incorrectly; disable it while establishing the baseline.

Keep the phone unlocked with `phone-receiver` in the foreground during the baseline and 90-second test. The app requests that Android keep the screen on, but aggressive vendor background management can freeze networking after the display has already locked. A TCP connection that opens but receives no HTTP response is a useful symptom of this condition; wake/unlock the phone and return to the receiver before changing ports or code.

## Install and run manually

Build first, then start the phone receiver before the glasses sender.

### 1. Install/start the phone receiver

```powershell
& ".\project A\scripts\Install-PartA.ps1" `
    -Role receiver `
    -Serial c1a1aa06 `
    -StreamPort 5000 `
    -RelayPort 8081
```

The receiver starts listening automatically. Read the phone IP shown in its interface.

### 2. Install/start the glasses sender

Replace `192.168.43.1` with the reachable phone IP shown by the receiver:

```powershell
& ".\project A\scripts\Install-PartA.ps1" `
    -Role sender `
    -Serial YM00DEC8P06371 `
    -PhoneHost 192.168.43.1 `
    -StreamPort 5000 `
    -Rotation 0
```

The script grants camera permission and auto-starts streaming. If the picture orientation is wrong, rerun with `-Rotation 90`, `180`, or `270`.

Both apps can also be started manually. The phone has configurable glasses and laptop ports; the glasses has configurable phone IP, port, and rotation plus Start/Stop controls.

### 3. Display the phone relay on the laptop

Open this address in a laptop browser, substituting the phone IP:

```text
http://192.168.43.1:8081/
```

Health endpoint:

```powershell
Invoke-RestMethod -Uri "http://192.168.43.1:8081/health"
```

If the phone displays video but the laptop cannot open the page, the glass-to-phone path works and the problem is specifically the laptop-to-phone route, client isolation, VPN, or an incorrect phone interface address.

## Android Studio workflow

Open the `project A` directory itself in Android Studio. Two Android run configurations/modules are available:

- `glass-sender` — select the Air 2 deployment target
- `phone-receiver` — select the CPH2611 deployment target

Running a module installs only that application. Avoid selecting the wrong module/device combination.

## Repeatable 90-second test

The phone app includes a **Run 90 s test** button. Start it only after frames are visible. It passes when it receives at least 90 frames, observes no disconnection, and sees no inter-frame gap of two seconds or more during the test.

The automated equivalent is:

```powershell
& ".\project A\scripts\Run-90SecondTest.ps1" `
    -GlassesSerial YM00DEC8P06371 `
    -PhoneSerial c1a1aa06 `
    -PhoneHost 192.168.43.1
```

While it runs, keep the laptop browser open at the displayed relay URL. The script checks the relay health endpoint, waits for the in-app test, and stores tagged logcat output under `project A\test-results\`. A script message is not sufficient evidence by itself: confirm the phone UI says `PASS` and visually inspect the browser throughout the run.

## Logs and metrics

The sender and receiver log CSV events to private app storage and mirror the same events to logcat under these tags:

```text
CS536Sender
CS536Receiver
```

Useful live commands:

```powershell
adb -s YM00DEC8P06371 logcat -s CS536Sender:I *:S
adb -s c1a1aa06 logcat -s CS536Receiver:I *:S
```

List private CSV logs:

```powershell
adb -s YM00DEC8P06371 shell run-as edu.purdue.cs536.smartglass.sender ls files/logs
adb -s c1a1aa06 shell run-as edu.purdue.cs536.smartglass.receiver ls files/logs
```

The UI and logs include frames, bytes, approximate rate, dropped sequence numbers, frame gaps/stalls, disconnects, JPEG encode time, and laptop-client count. `clock_delta_ms` is receiver wall time minus sender wall time; it is not a valid one-way latency unless the two device clocks are synchronized.

## Proving the video comes from the glasses

Use all of these checks during testing:

1. Leave the phone stationary with its camera application closed.
2. Move only the glasses; the phone and browser views must follow the glasses.
3. Cover the Air 2 camera with a finger; both downstream displays must darken.
4. Uncover it and point the glasses at a written identifier that is outside the phone camera's view.
5. Confirm the phone receiver manifest has no camera permission; only `glass-sender` requests camera access.
6. Confirm the receiver reports a network peer and increasing frame sequence numbers.

## ADB versus USB file transfer

These are separate layers:

- **MTP/file transfer:** Windows can browse files. This does not imply ADB exists.
- **ADB USB interface:** the glasses firmware must expose an Android debugging interface.
- **Windows ADB driver:** Windows must bind that interface to an Android ADB driver.
- **RSA authorization:** only after a transport exists can `adb devices` show `unauthorized` and the glasses display an authorization prompt.

INMO's public Air 2 repository documents a Settings → My Glasses risk-screen/password flow but does not document firmware-specific alternatives. Because the documented touchpad action previously did nothing on `IMOS BU_V2/0.065`, do not repeatedly retry it. Use the diagnostic script and follow [docs/ADB-TROUBLESHOOTING.md](docs/ADB-TROUBLESHOOTING.md). At the time of this implementation, the Air 2 is visible as an authorized ADB device, so deployment can proceed while that state remains.

## Classroom demonstration checklist

- [ ] Phone receiver started and showing its reachable IP/ports
- [ ] Air 2 preview visibly active
- [ ] Glasses sender status says `Streaming`
- [ ] Phone shows frames and increasing statistics
- [ ] Laptop browser displays `INMO Air 2 → Android phone → laptop`
- [ ] Cover/move-glasses proof demonstrates the camera source
- [ ] Start/Stop controls demonstrated
- [ ] 90-second test result and saved logs available
- [ ] USB cables/chargers and a fallback local hotspot available
- [ ] No VPN or client-isolated WLAN interfering

## Completing Part A in Git

Do not tag the current commit merely because it builds. Tag only after the full hardware path and continuous-stream test pass.

```powershell
git status
git add -- "project A"
git commit -m "Implement Part A smart-glass live streaming"
git push origin main
git tag -a BONUS-PartA -m "Completed and hardware-tested Part A"
git push origin BONUS-PartA
```

Keep the GitHub repository private and ensure the course staff account required by the assignment can access it.

## Primary references

- INMO Air 2 SDK documentation: <https://gitee.com/inmolens/docs/blob/master/README.en.md>
- Android camera-library guidance: <https://developer.android.com/media/camera/choose-camera-library>
- Android physical-device/ADB setup: <https://developer.android.com/studio/run/device>
- Windows OEM USB drivers: <https://developer.android.com/studio/run/oem-usb>

