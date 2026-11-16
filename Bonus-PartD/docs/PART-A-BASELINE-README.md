# Part A baseline README (kept for reference; Part D uses scripts/Start-PartD.ps1)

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

The baseline intentionally uses no native libraries, cloud services, or external runtime dependencies. INMO's public Air 2 documentation recommends Android's legacy `Camera.open(0)` for the RGB camera, so the sender uses camera ID `0` despite the API being deprecated on general-purpose Android devices. Frames are JPEG encoded with Android platform APIs. This avoids assuming that a particular H.264 encoder works on the customized Air 2 firmware. The sender uses adaptive JPEG quality, resolution, and frame rate instead of MPEG-DASH so the live view does not require multi-second media segments.

## Poor-Wi-Fi handling

The sender measures rolling encode and socket-write time and automatically selects one of these tiers:

| Network tier | Encoded size | JPEG quality | Target FPS |
|---|---:|---:|---:|
| GOOD | 640x480 | 70 | 10 |
| MODERATE | 640x480 | 50 | 6 |
| POOR | 320x240 | 35 | 3 |

Camera frames are throttled to the selected target instead of accumulating in a queue. If encoding or TCP writes cannot keep up, new preview frames are dropped so old video is not intentionally queued by the app. A five-second send-stall watchdog closes the socket, immediately selects POOR, and reconnects with 1/2/4/8/15-second capped exponential backoff. Sustained healthy samples gradually restore quality. The glasses, phone, laptop page, CSV logs, and Logcat report the current tier, quality, target FPS, send time, and encoded dimensions.

## Verified development environment

The following was read through ADB on October 25, 2026:

| Device | Android | API | ABI | ADB serial |
|---|---:|---:|---|---|
| INMO Air 2 | 9 | 28 | `armeabi-v7a, armeabi` | `YM00DEC8P06371` |
| OnePlus CPH2611 | 14 | 34 | `arm64-v8a, armeabi-v7a, armeabi` | `c1a1aa06` |

The reported glasses firmware is `IMOS BU_V2/0.065`.

Both applications and Android lint have built successfully on the laptop. Earlier debug APKs were installed on both devices; logs confirmed that Air 2 camera ID 0 opened at 640x480 and that the phone receiver listened successfully on TCP 5000 and HTTP 8081. The adaptive-streaming revision builds and passes lint, but has not yet been installed or exercised on the Air2 because the glasses were absent from ADB during its final check. End-to-end network streaming and continuous playback longer than one minute remain unverified. Do not treat a successful build or camera-open event as proof of a successful stream.

At that check, the Air 2 was `192.168.137.168/24` and the laptop hotspot interface was `192.168.137.1/24`; the phone had no non-loopback IPv4 address. Connect the phone to the same Windows hotspot before attempting the remaining test.

Port 8080 was already occupied by another service on the verified OnePlus, so this project uses 8081 as its default laptop-relay port. A temporary Air 2-to-laptop sender diagnostic reached `CONNECTING` but timed out at the Windows hotspot host; this did not test the required Air 2-to-phone route and is not counted as an end-to-end result.

## Folder structure

```text
project A/
├── glass-sender/       Air 2 camera capture and TCP sender
├── phone-receiver/     Phone playback and laptop MJPEG relay
├── stream-common/      Shared, versioned frame protocol
├── scripts/            Single Windows build/deploy/diagnostic launcher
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

Use the single launcher in build-only mode:

```powershell
& ".\project A\scripts\Start-PartA.ps1" -BuildOnly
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

The launcher discovers serial numbers from `adb devices -l` each time it runs. It identifies the Air 2 by its model/product/device metadata (`Air2`, `ima02`, or `INMO`) and selects the single remaining authorized physical Android device as the phone. Emulators are excluded from automatic selection. It waits for missing devices and USB authorization, opens Wi-Fi settings when necessary, prints both selected serials and Wi-Fi addresses, builds and installs both applications, starts them in the correct order, opens the laptop stream, and checks the logs for a real received frame. It cannot select a protected Wi-Fi network or reconnect a missing USB device without your physical input.

If several glasses or phones are connected, the launcher stops with a list of candidates instead of guessing. Select the intended devices explicitly when needed (also supported for unrecognized glasses models):

```powershell
& ".\project A\scripts\Start-PartA.ps1" -GlassesSerial "YOUR_GLASSES_SERIAL" -PhoneSerial "YOUR_PHONE_SERIAL"
```

Either serial override may be used on its own; the other device is still discovered automatically. The serials in the historical environment table above are examples, not launcher defaults. Device discovery leaves the ADB server running so existing mirroring sessions can continue.

## Integrated gesture recognition on the phone

`Start-PartA.ps1` starts streaming with the classifier bundled in the phone APK
turned **off**, because inference adds phone load (and duplicates laptop work during
Part B collection). Pass `-Recognition` to start it on. Hand detection runs through MediaPipe (GPU preferred, CPU fallback); the
exported 400-tree gesture classifier runs on the phone CPU. No laptop recognition
service, browser tab, or USB connection is needed after the devices are started
and share Wi-Fi. The laptop remains an optional relay viewer and Part C logger.

- Use the phone's **Gesture recognition: Off / On** dropdown to pause/resume
  inference. The signal appears below it; raw video continues when recognition is off.
- Three quick taps on the glasses' right touchpad toggle the same switch. Keep
  consecutive taps within about 0.65 seconds with the sender app foregrounded.
- Use `-Recognition` to start with recognition on (`-NoRecognition` is still
  accepted and forces it off). The phone dropdown or glasses can enable the local
  model at any time without launching laptop Python.
- `http://PHONE_IP:8081/recognition` reports runtime, CPU/GPU delegate, model score,
  inference duration, and trial-model status. Add `?after_prediction=0` to retrieve
  the bounded prediction buffer used by Part C, including its session ID.

The current model was trained on one session and is an unevaluated trial. Its
Android forest and feature transform matched all 1,633 saved Python predictions.
On the Pixel 5, a saved-image replay confirmed GPU inference and recognition;
this is not an independent accuracy test or an end-to-end Wi-Fi field trial.

To update models after retraining, run `project B/scripts/export_android.py` using
Part B's Python environment, then rebuild and reinstall the phone APK. The export
contains learned thresholds and leaf probabilities, not new handwritten pose rules.

The Air2 firmware reports single taps as Enter and double taps as Back, per
[INMO's touchpad documentation](https://gitee.com/inmolens/docs/blob/master/README.en.md).
The sender briefly delays these actions to recognize triple taps, including
single-plus-double sequences. Swipes and long presses do not count as screen taps.

## Diagnose connected devices

```powershell
& ".\project A\scripts\Start-PartA.ps1" -Diagnose
```

This reports Windows USB/MTP/ADB interfaces, ADB authorization, Android versions, ABIs, USB configuration, and the current Wi-Fi IPv4 address for each authorized device.

## Local-network setup

All three devices must be able to make peer-to-peer connections.

Recommended classroom setup:

1. Enable the phone hotspot.
2. Connect the Air 2 and laptop to that hotspot.
3. Open the phone receiver. It lists each local IPv4 address as `interface=address`.
4. Choose the address reachable from both the glasses and laptop.

Home Wi-Fi or a small travel router also works. Campus and enterprise Wi-Fi networks often isolate wireless clients. Symptoms include successful internet access on every device but `Connection refused` or timeouts between devices. If PAL3.0 blocks peer connections, use a personal hotspot/travel router for the demonstration and record client isolation as an observed network condition rather than changing random app settings.

Windows Firewall may prompt when the laptop opens the phone relay. The HTTP server runs on the phone, so normally no inbound Windows firewall rule is needed. A VPN on the phone or laptop can route local traffic incorrectly; disable it while establishing the baseline.

Keep the phone unlocked with `phone-receiver` in the foreground during the continuous run. The app requests that Android keep the screen on, but aggressive vendor background management can freeze networking after the display has already locked. A TCP connection that opens but receives no HTTP response is a useful symptom of this condition; wake/unlock the phone and return to the receiver before changing ports or code.

## Launcher options

The normal command builds, installs, launches, and opens the laptop page:

```powershell
& ".\project A\scripts\Start-PartA.ps1"
```

Useful variants:

```powershell
# Reuse the existing APKs and start faster
& ".\project A\scripts\Start-PartA.ps1" -SkipBuild

# Correct a sideways camera image
& ".\project A\scripts\Start-PartA.ps1" -SkipBuild -Rotation 90

# Start without opening a browser
& ".\project A\scripts\Start-PartA.ps1" -SkipBuild -NoBrowser

# Supply both Wi-Fi addresses when starting instead of using auto-detection
& ".\project A\scripts\Start-PartA.ps1" `
    -PhoneIp 192.168.137.120 `
    -GlassesIp 192.168.137.168
```

`-PhoneIp` and `-GlassesIp` are optional. If omitted, the launcher detects the same devices' current `wlan0` addresses and uses those as the defaults. An entered phone address controls the Air2 destination and laptop URL. The glasses address is displayed and checked against ADB detection; the local glasses interface itself is assigned by Wi-Fi, not by the application. The Air2 phone-host field is editable and remembers the last entered address, with no fixed IP embedded in the app.

The browser page shows the same video, connection state, elapsed time, frame count, dropped frames, stalls, FPS, bitrate, clock delta, and peer that the phone displays. Its machine-readable endpoint is `http://PHONE_IP:8081/status`.

Detailed statistics are hidden by default on both the Air2 and phone. Press **Show stats** to reveal them and **Hide stats** to collapse them again. The laptop page continues showing state and metrics for classroom monitoring.

On the phone, the receiver and laptop-relay setup automatically collapses when the glasses make their first connection, giving the video more screen space. Press **Show receiver & relay** to reopen the addresses, ports, and start/stop controls, or **Hide receiver & relay** to collapse them again. Connection status and the separate statistics control remain available.

On the Air2, press **Hide entire view** to replace the camera preview and all controls with a completely black screen. Camera capture and streaming continue underneath the privacy cover, so the phone and laptop still receive video even though the wearer cannot see it. Tap anywhere on the black glasses screen to restore the preview and controls; this does not stop the stream.

If the phone displays video but the laptop cannot open the page, the glasses-to-phone path works and the problem is specifically the laptop-to-phone route, client isolation, VPN, or an incorrect phone interface address.

## Android Studio workflow

Open the `project A` directory itself in Android Studio. Two Android run configurations/modules are available:

- `glass-sender` — select the Air 2 deployment target
- `phone-receiver` — select the CPH2611 deployment target

Running a module installs only that application. Avoid selecting the wrong module/device combination.

## Continuous-run verification

There is no fixed-duration test mode. The elapsed timer starts when streaming connects and continues until streaming stops. For the assignment, keep both the phone and laptop displays visible until the timer passes `01:00`; a run past `01:30` provides a useful margin. Confirm that frames and elapsed time continue increasing without a disconnect, and record the demonstration if evidence is required.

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

INMO's public Air 2 repository documents a Settings → My Glasses risk-screen/password flow but does not document firmware-specific alternatives. Because the documented touchpad action previously did nothing on `IMOS BU_V2/0.065`, do not repeatedly retry it. Run `Start-PartA.ps1 -Diagnose` and follow [docs/ADB-TROUBLESHOOTING.md](docs/ADB-TROUBLESHOOTING.md). At the time of this implementation, the Air 2 is visible as an authorized ADB device, so deployment can proceed while that state remains.

## Classroom demonstration checklist

- [ ] Phone receiver started and showing its reachable IP/ports
- [ ] Air 2 preview visibly active
- [ ] Glasses sender status says `Streaming`
- [ ] Phone shows frames and increasing statistics
- [ ] Laptop browser displays the same video, state, elapsed timer, and metrics as the phone
- [ ] Cover/move-glasses proof demonstrates the camera source
- [ ] Start/Stop controls demonstrated
- [ ] Continuous elapsed timer passes `01:00` without disconnection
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

