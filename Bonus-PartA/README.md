# CS 536 Bonus Project — Part A: live streaming from smart glasses

Part A streams the INMO Air 2 camera to an Android phone app, plays it there, and relays
the same video to a laptop browser (glasses → phone → laptop). It is two Android apps:

- **`glass-sender`** runs on the glasses. It captures camera frames, JPEG-encodes them and
  sends them to the phone over one TCP connection (port 5000).
- **`phone-receiver`** runs on the phone. It shows the video and serves it to the laptop
  as an MJPEG web page (port 8081). It also carries the Part B gesture model, so the
  phone can recognize gestures on its own.

This folder is self-contained: it builds and runs Part A only. Git tag: **`BONUS-PartA`**.

---

## 1. Run it manually (any OS, no PowerShell scripts)

### 1.1 What you need

| Item | Details |
|---|---|
| Laptop | Windows, macOS or Linux |
| Android Studio | https://developer.android.com/studio. Its bundled JDK (`jbr`) is used to build |
| Android SDK | Install with **Android Studio > Tools > SDK Manager**: **Android API 37** (SDK Platform), **Android SDK Build-Tools**, **Android SDK Platform-Tools** (provides `adb`) |
| Glasses | INMO Air 2 (Android 9). The app targets Android 8.0+ (API 26) |
| Phone | Any Android 8.0+ phone (tested on Samsung, OnePlus CPH2611 and Pixel 5) |
| Network | One Wi-Fi network that the glasses, phone and laptop all join and that lets devices reach each other (no client isolation). A laptop or phone hotspot works; campus Wi-Fi such as PAL3.0 usually blocks device-to-device traffic |
| Internet | Needed on the first build (Gradle downloads itself and the Android plugin) |

Make `adb` reachable: add `<Android SDK>/platform-tools` to your `PATH`. The SDK is in
`%LOCALAPPDATA%\Android\Sdk` on Windows, `~/Library/Android/sdk` on macOS and
`~/Android/Sdk` on Linux.

### 1.2 Prepare the devices so the apps can be installed

**Phone (Samsung or any Android phone):**

1. Turn on Developer options: **Settings > About phone > Software information**, tap
   **Build number** seven times. (Other brands: **Settings > About phone > Build number**.)
2. Turn on **Settings > Developer options > USB debugging**.
3. **Samsung only:** turn off **Settings > Security and privacy > Auto Blocker**
   (One UI 6 and later). While it is on, it blocks app installs over USB.
4. **Samsung on Windows:** if `adb devices` shows nothing, install the Samsung Android
   USB Driver (https://developer.samsung.com/android-usb-driver).
5. Connect the phone by USB and accept **Allow USB debugging?** on the phone.
6. Recommended: keep the receiver app from being frozen in the background. On Samsung,
   add it under **Settings > Battery > Background usage limits > Never sleeping apps**
   after installing it.

**Glasses (INMO Air 2):**

1. Enable ADB as INMO documents it: open **Settings > My Glasses**, long-press the
   temple twice to reach the ADB risk page, then long-press again to reach password
   entry. Ask the course staff for the password if needed.
2. Connect the glasses by USB and accept the debugging prompt on the glasses.

**Check that both devices are ready:**

```text
adb devices -l
```

Both must say `device`. The glasses show `model:Air2`. Note both serial numbers; the
commands below call them `GLASSES_SERIAL` and `PHONE_SERIAL`.

### 1.3 Get the trained gesture model (needed only for on-phone recognition)

Streaming works without this step. The phone's gesture model,
`gesture_forest.bin` (107 MB), is too large for a Git repository, so it is attached
to the **`BONUS-PartB`** GitHub release:

https://github.com/spotz32/CS53600_Bonus/releases/tag/BONUS-PartB

Download `gesture_forest.bin` (in a browser while signed in, since the repository is
private) and put it at:

```text
Bonus-PartA/phone-receiver/src/main/assets/gesture_forest.bin
```

Its SHA-256 is
`894b09b45a95ceb246a8286432f77e776758d2c5872ecb1ecb42540f75b52ae2`
(`certutil -hashfile gesture_forest.bin SHA256` on Windows,
`shasum -a 256 gesture_forest.bin` on macOS/Linux). Without it the app still streams
and shows a model error only when recognition is turned on.

### 1.4 Build both apps

From this folder (`Bonus-PartA`), point `JAVA_HOME` at Android Studio's JDK and run the
Gradle wrapper:

```text
# Windows (cmd)
set JAVA_HOME=C:\Program Files\Android\Android Studio\jbr
gradlew.bat assembleDebug

# macOS
export JAVA_HOME="/Applications/Android Studio.app/Contents/jbr/Contents/Home"
./gradlew assembleDebug

# Linux
export JAVA_HOME=<android-studio>/jbr
./gradlew assembleDebug
```

If Gradle cannot find the SDK, create `local.properties` in this folder with
`sdk.dir=<path to your Android SDK>` (use `\\` or `/` in Windows paths). The two APKs are:

```text
glass-sender/build/outputs/apk/debug/glass-sender-debug.apk
phone-receiver/build/outputs/apk/debug/phone-receiver-debug.apk
```

### 1.5 Install the apps on the devices

```text
adb -s PHONE_SERIAL   install -r phone-receiver/build/outputs/apk/debug/phone-receiver-debug.apk
adb -s GLASSES_SERIAL install -r glass-sender/build/outputs/apk/debug/glass-sender-debug.apk
adb -s GLASSES_SERIAL shell pm grant edu.purdue.cs536.smartglass.sender android.permission.CAMERA
```

Both installs must end with `Success`. Confirm with
`adb -s PHONE_SERIAL shell pm list packages cs536` (shows `…smartglass.receiver`) and
`adb -s GLASSES_SERIAL shell pm list packages cs536` (shows `…smartglass.sender`).
If an install fails with `INSTALL_FAILED_UPDATE_INCOMPATIBLE` or a version error,
uninstall the old copy first (`adb -s SERIAL uninstall <package>`) or add `-d`.

*Alternative:* open this folder in Android Studio, pick the `phone-receiver` run
configuration with the phone as the target and press Run, then do the same for
`glass-sender` with the glasses as the target.

### 1.6 Start streaming

1. Connect the glasses, phone and laptop to the same Wi-Fi network.
2. Find the phone's Wi-Fi address. The receiver app lists it on screen as
   `interface=address`, or run `adb -s PHONE_SERIAL shell ip -f inet addr show wlan0`.
   (If the phone itself is the hotspot, use the address the app lists for the hotspot
   interface.) This is `PHONE_IP` below.
3. **Start the phone app first.** Open **CS 536 Phone Receiver** and press **Start receiver**, or:

   ```text
   adb -s PHONE_SERIAL shell am start -n edu.purdue.cs536.smartglass.receiver/.MainActivity --ei stream_port 5000 --ei relay_port 8081 --ez auto_start true --ez recognition_enabled false
   ```

   Use `--ez recognition_enabled true` to start with gesture recognition on.
4. **Then start the glasses app.** Open **CS 536 Glass Sender** on the glasses, type `PHONE_IP`
   and port `5000`, and press **Start stream**, or:

   ```text
   adb -s GLASSES_SERIAL shell am start -n edu.purdue.cs536.smartglass.sender/.MainActivity --es host PHONE_IP --ei port 5000 --ei relay_port 8081 --ei rotation 0 --ez auto_start true
   ```

   Change `rotation` (0/90/180/270) if the image is turned.
5. **Laptop view:** open `http://PHONE_IP:8081/` in a browser.

The video now plays on the phone and in the browser. Keep the phone unlocked with the
receiver in the foreground. Let the elapsed timer pass **01:00** to show a continuous
run longer than one minute.

**Gesture recognition (Part B on the phone):** turn it on or off with the phone's
**Gesture recognition** dropdown, or by triple-tapping the glasses' right touchpad
(taps within about 0.65 s). The recognized gesture appears on the phone, in the browser,
and in green on the glasses.

**Stop:** press **Stop stream** (glasses) or **Stop receiver** (phone), or
`adb -s GLASSES_SERIAL shell am force-stop edu.purdue.cs536.smartglass.sender` and
`adb -s PHONE_SERIAL shell am force-stop edu.purdue.cs536.smartglass.receiver`.

### 1.7 If no video appears

| Symptom | Fix |
|---|---|
| Glasses say `Connection refused` or time out | Wrong `PHONE_IP`, the receiver is not started, or the Wi-Fi isolates clients. Use a hotspot |
| Browser cannot open `http://PHONE_IP:8081/` | Laptop on a different network, or a VPN is on. Disable the VPN |
| Video stops after the phone screen locks | Unlock the phone and bring the receiver to the front; on Samsung add it to *Never sleeping apps* |
| Live logs | `adb -s GLASSES_SERIAL logcat -s CS536Sender:I *:S` and `adb -s PHONE_SERIAL logcat -s CS536Receiver:I *:S` |

---

## 2. Optional: PowerShell scripts for Windows

On Windows these scripts do all of Section 1 for you: they find both devices, read the
phone's IP, build, install, start both apps in the right order, wait for the first
camera frame and open the laptop page. They expect Android Studio in
`C:\Program Files\Android\Android Studio` and the SDK in `%LOCALAPPDATA%\Android\Sdk`
(the defaults). Device preparation (Section 1.2) and the model download (Section 1.3)
are still manual.

If PowerShell refuses to run scripts, run this once:
`Set-ExecutionPolicy -Scope CurrentUser RemoteSigned`

```powershell
.\Install-PartA.ps1                       # check every prerequisite and build both apps
.\scripts\Start-PartA.ps1                 # build, install, start streaming, open the laptop view
.\scripts\Start-PartA.ps1 -Recognition    # same, with on-phone gesture recognition on
```

| `Start-PartA.ps1` option | Effect |
|---|---|
| `-PhoneIp 192.168.137.32` | Use this phone address instead of detecting it |
| `-GlassesSerial X -PhoneSerial Y` | Choose devices when several are connected |
| `-Rotation 0/90/180/270` | Rotate the camera image |
| `-SkipBuild` | Reinstall and start without rebuilding |
| `-BuildOnly` | Build and lint only; no devices needed |
| `-Diagnose` | Print a USB/ADB diagnosis for each connected device |
| `-NoBrowser` | Do not open the laptop browser |

`.\Install-PartA.ps1 -SkipBuild` only checks the prerequisites.

---

## 3. File structure

```text
Bonus-PartA/
├── README.md
├── Install-PartA.ps1        (optional) checks prerequisites and builds both apps
├── scripts/
│   └── Start-PartA.ps1      (optional) build, install, start and open the laptop view
├── glass-sender/            glasses app
│   └── src/main/java/.../sender/
│       ├── MainActivity.java              camera capture, connection, UI, triple-tap
│       ├── JpegEncoder.java               NV21 → JPEG
│       ├── AdaptiveQualityController.java GOOD / MODERATE / POOR tiers
│       └── SessionLogger.java             CSV + logcat events
├── phone-receiver/          phone app
│   ├── src/main/java/.../receiver/
│   │   ├── MainActivity.java              playback, controls, recognition dropdown
│   │   ├── StreamReceiver.java            TCP frame receiver
│   │   ├── RelayHttpServer.java           laptop MJPEG page, /status, /recognition
│   │   ├── PhoneGestureRecognizer.java    MediaPipe hands + gesture forest on the phone
│   │   └── LatestFrame.java, RecognitionControl.java, SessionLogger.java
│   └── src/main/assets/     hand_landmarker.task, gesture_model_metadata.json,
│                            gesture_forest.bin (download, Section 1.3)
├── stream-common/           code shared by both apps
│   └── src/main/java/.../protocol/  StreamProtocol (frame format), GestureForest, TapSequence
└── gradlew, gradlew.bat, gradle/, *.gradle.kts   Gradle wrapper and build files
```

Part A collects no field data of its own; its evaluation is in Part C.

---

## 4. How it works and how it meets the assignment

The assignment asks for live video from the smart glasses, shown in an Android app on a
phone and on a connected laptop, running continuously for more than one minute, with a
demo in class.

```text
INMO Air 2 camera (ID 0, NV21 preview)
        │  JPEG frames over one TCP connection (port 5000)
        ▼
phone-receiver ──► Android ImageView playback on the phone
        │
        └─► HTTP/MJPEG relay (port 8081) ──► laptop browser
```

- **Camera:** INMO's Air 2 documentation recommends the legacy `Camera.open(0)` for the
  RGB camera, so the sender uses it. Frames are JPEG-encoded with Android platform APIs
  (no native libraries, cloud services or a particular H.264 encoder).
- **Laptop display:** the browser relay is a real glasses → phone → laptop data path, not
  screen mirroring. Port 8081 is used because 8080 was taken on one test phone.
- **Poor Wi-Fi:** the sender picks a tier from its encode and socket-write times, drops
  frames instead of queuing them, and reconnects with 1/2/4/8/15 s backoff after a
  5-second send stall.

  | Tier | Size | JPEG quality | Target FPS |
  |---|---:|---:|---:|
  | GOOD | 640x480 | 70 | 10 |
  | MODERATE | 640x480 | 50 | 6 |
  | POOR | 320x240 | 35 | 3 |

- **Continuous run:** the timer starts when streaming connects and runs until Stop. Field
  runs in Part C kept streaming for 210–300 s per run (40 completed 210 s runs in the first
  capture alone).
- **Known limitation:** after a Wi-Fi outage on the glasses, this baseline can freeze and
  not recover. Part C measured this and Part D fixes it.
- **Logs:** both apps write CSV events to private app storage and to logcat
  (`CS536Sender`, `CS536Receiver`): frames, bytes, rate, dropped sequence numbers, gaps,
  disconnects and encode time. `clock_delta_ms` is not one-way latency unless the device
  clocks are synchronized.

### Showing that the video comes from the glasses

1. Keep the phone still with its own camera app closed; move only the glasses — both
   views follow the glasses.
2. Cover the Air 2 camera with a finger — both views go dark.
3. Only `glass-sender` requests camera permission; the phone app has none.

### In-class demo checklist

- [ ] Receiver started on the phone and showing its IP and ports
- [ ] Glasses sender says `Streaming`; phone shows frames and rising counters
- [ ] Laptop browser shows the same video, state, timer and metrics
- [ ] Cover / move-the-glasses proof done
- [ ] Start/Stop shown; timer passes `01:00` without a disconnect
- [ ] USB cables, chargers and a backup hotspot on hand; no VPN

### References

- INMO Air 2 SDK documentation: <https://gitee.com/inmolens/docs/blob/master/README.en.md>
- Android device setup for ADB: <https://developer.android.com/studio/run/device>
- Android OEM USB drivers: <https://developer.android.com/studio/run/oem-usb>
