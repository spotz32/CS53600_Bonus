# CS 536 Bonus Project — Part D: a smoother, self-recovering live stream

Part D enhances one aspect of the system: **the smoothness and reliability of the live
video**. Part C found that Part A's video froze for good after a Wi-Fi outage on the
glasses, took about 10 s to recover after a phone outage, and ran below its 10 FPS
target. Part D is a new version of the glasses and phone apps (stream protocol v3:
acknowledgements, heartbeats, connection takeover and adaptive pacing up to 30 FPS) that
fixes this, plus a matched field comparison against Part A.

This folder is self-contained:

- the Part D apps are in this folder (`glass-sender/`, `phone-receiver/`, `stream-common/`);
- a copy of the baseline Part A apps is in `partA/`, used for matched A-vs-D comparisons;
- a copy of the Part C capture and analysis harness is in `partC/`.

Git tag: **`BONUS-PartD`**.

---

## 1. Run it manually (any OS, no PowerShell scripts)

### 1.1 What you need

| Item | Details |
|---|---|
| Android build tools | Android Studio with **Android API 37**, **Build-Tools** and **Platform-Tools** (`adb` on your `PATH`), installed with **Tools > SDK Manager**. Its bundled JDK (`jbr`) builds the apps and runs the tests |
| Devices | INMO Air 2 glasses and an Android 8.0+ phone (tested on Samsung, OnePlus CPH2611 and Pixel 5), on one Wi-Fi network without client isolation. A laptop or phone hotspot works |
| Python (comparison runs only) | **Python 3.11, 64-bit** |
| Internet | Needed on the first build and the Python install |

### 1.2 Prepare the devices so the apps can be installed

**Phone (Samsung or any Android phone):**

1. **Settings > About phone > Software information**, tap **Build number** seven times to
   turn on Developer options; then turn on **Developer options > USB debugging**.
2. **Samsung:** turn off **Settings > Security and privacy > Auto Blocker** (it blocks USB
   installs). On Windows, install the Samsung Android USB Driver if `adb devices` shows
   nothing. After installing, add the receiver under **Settings > Battery > Background
   usage limits > Never sleeping apps**.
3. Connect by USB and accept **Allow USB debugging?**

**Glasses (INMO Air 2):** enable ADB in **Settings > My Glasses** (long-press the temple
twice for the ADB risk page, long-press again for password entry), connect by USB and
accept the debugging prompt.

Check with `adb devices -l`: both must say `device` (the glasses show `model:Air2`). The
commands below call the serials `GLASSES_SERIAL` and `PHONE_SERIAL`.

### 1.3 Get the trained gesture model (only for recognition)

Streaming works without it. For on-phone gesture recognition, copy
`gesture_forest.bin` (107 MB, a custom model too large for Git) from the submitted
`Bonus-PartB.zip` (`Bonus-PartB/partA/phone-receiver/src/main/assets/gesture_forest.bin`)
and put it in
`phone-receiver/src/main/assets/` (and in `partA/phone-receiver/src/main/assets/` for
recognition-on comparisons). SHA-256:
`894b09b45a95ceb246a8286432f77e776758d2c5872ecb1ecb42540f75b52ae2`.

### 1.4 Build and install the Part D apps

From `Bonus-PartD`:

```text
# Windows (cmd)
set JAVA_HOME=C:\Program Files\Android\Android Studio\jbr
gradlew.bat assembleDebug
# macOS / Linux: export JAVA_HOME=<Android Studio>/jbr (macOS: .../Contents/jbr/Contents/Home), then ./gradlew assembleDebug

adb -s PHONE_SERIAL   install -r -d phone-receiver/build/outputs/apk/debug/phone-receiver-debug.apk
adb -s GLASSES_SERIAL install -r -d glass-sender/build/outputs/apk/debug/glass-sender-debug.apk
adb -s GLASSES_SERIAL shell pm grant edu.purdue.cs536.smartglass.sender android.permission.CAMERA
```

Both installs must end with `Success`. If Gradle cannot find the SDK, add
`local.properties` with `sdk.dir=<path to your Android SDK>`.

**Install both Part D apps together.** Part D uses the same package names as Part A, so
installing it replaces Part A on the device. Part D speaks protocol v3 and rejects a
Part A sender with a version error, so a mixed pair will not stream.

### 1.5 Run Part D live

1. Put the glasses, phone and laptop on the same Wi-Fi. Read the phone's address from the
   receiver screen or `adb -s PHONE_SERIAL shell ip -f inet addr show wlan0` (`PHONE_IP`).
2. Phone first — open **CS 536 Phone Receiver** and press **Start receiver**, or:

   ```text
   adb -s PHONE_SERIAL shell am start -n edu.purdue.cs536.smartglass.receiver/.MainActivity --ei stream_port 5000 --ei relay_port 8081 --ez auto_start true --ez recognition_enabled false
   ```

3. Then the glasses — open **CS 536 Glass Sender**, enter `PHONE_IP` and port `5000`, press
   **Start stream**, or:

   ```text
   adb -s GLASSES_SERIAL shell am start -n edu.purdue.cs536.smartglass.sender/.MainActivity --es host PHONE_IP --ei port 5000 --ei relay_port 8081 --ei rotation 0 --ez auto_start true
   ```

4. Open `http://PHONE_IP:8081/` on the laptop. `http://PHONE_IP:8081/status` shows
   `build: "PartD"`, the current FPS and the age of the last frame.

**Seeing the enhancement:** while streaming, turn Wi-Fi off on the glasses (or the phone)
for about 5 s and back on. The phone shows `STALLED` with the frame age, and the video
returns a few seconds after Wi-Fi rejoins. Under the same test, Part A stays frozen after
a glasses outage.

Gesture recognition: start the phone with `--ez recognition_enabled true`, or
triple-tap the glasses touchpad. It stays on until turned off with the glasses'
recognition button or the phone dropdown.

### 1.6 Regression tests (no devices)

From `Bonus-PartD`, with Android Studio's JDK (`jbr/bin`) on your `PATH`. These commands
use a Unix-style shell (macOS, Linux, or Git Bash on Windows):

```text
javac -d build/partd-tests $(find stream-common/src -name '*.java' ! -name GestureForestParityTest.java)
java -cp build/partd-tests edu.purdue.cs536.smartglass.link.LinkControllerTest
java -cp build/partd-tests edu.purdue.cs536.smartglass.protocol.TapSequenceTest

P=edu/purdue/cs536/smartglass
javac -d build/partd-rx stream-common/src/main/java/$P/protocol/StreamProtocol.java \
  phone-receiver/src/main/java/$P/receiver/StreamReceiver.java \
  phone-receiver/src/main/java/$P/receiver/LatestFrame.java \
  phone-receiver/src/test/java/$P/receiver/StreamReceiverTakeoverTest.java
java -cp build/partd-rx edu.purdue.cs536.smartglass.receiver.StreamReceiverTakeoverTest 15536
```

Expected output: `Link controller tests passed (30 checks).`, `Tap sequence tests passed.`
and `PART D RECEIVER: PASS`. The last test replays the Part C failure (a silent half-open
sender, then a reconnect): Part A delivered 0 of 20 frames after the reconnect; Part D
must deliver 20 of 20.

### 1.7 Matched Part A vs Part D field comparison

Set up the embedded Part C harness once, from `Bonus-PartD`:

```text
py -3.11 -m venv partC/.venv                       (python3.11 on macOS/Linux)
partC\.venv\Scripts\python -m pip install -e partC  (partC/.venv/bin/python on macOS/Linux)
```

**1. Plan the same 10 runs (150 s each: 2 normal + 8 Wi-Fi outage runs) for each build:**

```text
partC\.venv\Scripts\python -m partc.sessions prepare --root data/my-PartA --setting "Office, seated" --network "Laptop hotspot (5 GHz)" --route "glasses -> phone -> laptop over Wi-Fi" --scenario my_wifi_test --duration 150 --seed 536 --run-ids r01-normal-01-none r01-normal-02-none r01-wifi-01-none r01-wifi-02-none r01-wifi-03-none r01-wifi-04-none r01-wifi-05-none r01-wifi-06-none r01-wifi-07-none r01-wifi-08-none
```

Repeat with `--root data/my-PartD`. The same seed gives both builds the same outage
schedule.

**2. Part A block:** build and install the apps in `partA/` (same commands as 1.4, run in
`partA/`), start them as in 1.5, then:

```text
partC\.venv\Scripts\python -u -m partc.sessions run --root data/my-PartA --phone-ip PHONE_IP --phone-serial PHONE_SERIAL --glasses-serial GLASSES_SERIAL --expected-ssid "YOUR_WIFI_NAME"
```

**3. Part D block:** install the Part D apps (1.4), start them (1.5), and run the same
command with `--root data/my-PartD`.

**4. Analyze and compare** (no devices):

```text
partC\.venv\Scripts\python -m partc.sessions analyze --root data/my-PartA
partC\.venv\Scripts\python -m partc.sessions analyze --root data/my-PartD
partC\.venv\Scripts\python scripts/compare_partd.py --baseline data/my-PartA --partd data/my-PartD --labels PartA PartD
```

Results go to `data/my-PartD/processed/partd_vs_parta/`: `REPORT.md`, `kpi_by_group.csv`,
`matched_runs.csv`, `matched_outages.csv` and `partd_vs_parta.png`.
`scripts/create_comparison_figures.py` redraws the final comparison figures from the
retained captures into `figures/parta_vs_partd/`.

For gesture-timing pairs, plan one 300 s run per build with
`--run-ids r01-normal-01-phone`, start each build with recognition on, and run
`python -m partc.sessions prompt --root <capture>` in a second terminal during the run.

---

## 2. Optional: PowerShell scripts for Windows

These automate Section 1 on Windows (default Android Studio and SDK locations): device
detection, phone IP, build, install, start order, and switching builds between the A
and D blocks. Device preparation and copying the model from `Bonus-PartB.zip` are still manual. If PowerShell
refuses to run scripts: `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned`.

```powershell
.\Install-PartD.ps1                      # partC\.venv + harness, builds partA\ and the Part D apps
.\scripts\Start-PartD.ps1                # build, install, start Part D, open http://PHONE_IP:8081/
.\scripts\Start-PartD.ps1 -Recognition   # same, with on-phone gesture recognition
.\scripts\Start-PartD.ps1 -BuildOnly     # build + lint only, no devices
.\scripts\Test-PartD.ps1                 # the three regression tests from 1.6
```

`Start-PartD.ps1` takes the same options as Part A: `-PhoneIp`, `-GlassesSerial`,
`-PhoneSerial`, `-Rotation`, `-SkipBuild`, `-NoBrowser` and `-Diagnose`.

Matched comparisons (plan both captures first, as in 1.7 step 1):

```powershell
.\scripts\Start-AttWifiComparison.ps1 -Build Both -PhoneIp PHONE_IP -PhoneSerial PHONE_SERIAL `
    -GlassesSerial GLASSES_SERIAL -ExpectedSsid "YOUR_WIFI_NAME" `
    -PartACapture .\data\my-PartA -PartDCapture .\data\my-PartD      # ~1 hour: A block, D block, compare
.\scripts\Start-GestureComparison.ps1 -PhoneIp PHONE_IP `
    -PartACapture .\data\my-gesture-PartA -PartDCapture .\data\my-gesture-PartD
.\scripts\Start-IPhoneHotspotCapture.ps1 -Ssid "iPhone" -Location "Campus building" -Plan Matched
```

---

## 3. File structure

```text
Bonus-PartD/
├── README.md
├── Install-PartD.ps1            (optional) Python + Android install
├── glass-sender/                Part D glasses app
│   └── src/main/java/.../sender/
│       ├── MainActivity.java    connection lifecycle, ACK reader, link ticker, network callbacks,
│       │                        camera FPS range, Wi-Fi lock, triple-tap
│       ├── JpegEncoder.java     single-encode half-scale for the POOR tier
│       └── SessionLogger.java
├── phone-receiver/              Part D phone app
│   ├── src/main/java/.../receiver/
│   │   ├── StreamReceiver.java  newest connection wins, read timeout, ACKs
│   │   ├── MainActivity.java    newest-frame decode thread, Wi-Fi lock, truthful status
│   │   ├── RelayHttpServer.java laptop MJPEG relay and extended /status
│   │   └── PhoneGestureRecognizer.java, LatestFrame.java, RecognitionControl.java, SessionLogger.java
│   ├── src/main/assets/         gesture model files (gesture_forest.bin: from Bonus-PartB.zip)
│   └── src/test/java/.../StreamReceiverTakeoverTest.java
├── stream-common/
│   ├── src/main/java/.../protocol/StreamProtocol.java   protocol v3: FRAME, HEARTBEAT, ACK
│   ├── src/main/java/.../link/LinkController.java       pacing, window, RTT, liveness, tiers
│   └── src/test/java/...        LinkControllerTest, TapSequenceTest
├── scripts/
│   ├── compare_partd.py         matched A-vs-D tables, report and figure
│   ├── create_comparison_figures.py   final comparison figures
│   └── Start-PartD.ps1, Test-PartD.ps1, Start-AttWifiComparison.ps1,
│       Start-GestureComparison.ps1, Start-IPhoneHotspotCapture.ps1   (optional) Windows helpers
├── partA/                       copy of the baseline Part A apps (for matched comparisons)
├── partC/                       copy of the Part C capture/analysis harness
├── figures/                     comparison figures (created by create_comparison_figures.py)
└── data/                        field captures and raw traces (kept out of Git; available on request)
```

---

## 4. Problem, enhancement and evaluation

### Problem found in Part C (first capture: 40 runs on a 5 GHz hotspot)

| Condition | Part A result |
|---|---|
| Normal | 8.8 FPS median against a 10 FPS target; 1.33 Mbps |
| Glasses Wi-Fi off 3 × 5 s | **Video froze at the first outage and never returned** — 0 of 24 outages recovered |
| Phone Wi-Fi off 3 × 5 s | Video returned a median **10.4 s** after Wi-Fi came back; about 48 s of stalls per run |

Root causes, from the device logs:

1. **Half-open socket on the phone.** When the glasses lose Wi-Fi, no FIN/RST reaches the
   phone. The receiver read one connection at a time with no timeout, so it waited on the
   dead socket forever while the glasses' new connection sat unread.
2. **Sender hang.** Once that unread connection's buffers filled, the sender blocked in
   `write()`, and its watchdog (on the UI thread) hung behind it.
3. **Blind adaptation.** Quality tiers used socket-write time, which stays near 0 ms until
   the kernel buffer is full, so it never stepped down before a failure.
4. **Slow recovery.** 1/2/4/8/15 s backoff, and every reconnect restarted at the lowest
   tier and took about 11 s to climb back.
5. **Pacing.** A `now - last < 100 ms` gate on a 30 Hz camera skipped whole frames,
   giving 8.8 FPS instead of 10.

### Enhancement

Protocol v3 adds per-frame **acknowledgements from the phone** and **sender heartbeats** on
the same TCP connection; the transport is built on them.

| Part D mechanism | Fixes |
|---|---|
| Phone: newest connection wins; 3 s read timeout | 1 |
| Glasses: link is dead after 2.5 s without an ACK; close at the socket, off the UI thread | 2 |
| Glasses: at most 3–5 frames in flight; adapt on ACK round-trip time, window use and encode time | 3 |
| Glasses: reconnect after 0/0.25/0.5/1/2 s; Android network callbacks retry at once; resume at GOOD | 4 |
| Glasses: deadline pacing with 12 ms slack | 5 |
| New HIGH tier: 640x480, quality 60, **30 FPS** (GOOD is now 15 FPS); backs off if encoding uses > 80% of the frame time | Frame rate (encode ≈ 9 ms, so 30 FPS fits) |
| Phone decodes on its own thread (newest frame wins); Wi-Fi low-latency lock on both devices | Decode blocking and power-save stalls |
| Phone status shows `STALLED` with frame age; sender logs RTT and clock offset | Misleading status; no latency data in Part C |

H.264 was considered and not used: bandwidth is not the bottleneck (~4.5 Mbps at 30 FPS),
encoder support on the Air 2 firmware is unverified, inter-frame coding prevents dropping
frames at the source, and the laptop browser cannot show raw H.264 in an `<img>` tag.

Part D keeps the Part A package names, ports, CSV log format, event names and `/status`
fields, so the Part C harness measures both builds without changes. New fields are
additive (`build: "PartD"`, `protocolVersion`, `currentFps`, `lastFrameAgeMs`, `LINK_STATS`).

### Preliminary evaluation in the wild (matched A vs D runs)

| Setting (OnePlus CPH2611, recognition off) | Part A | Part D |
|---|---|---|
| Laptop hotspot: glasses outages with video recovered | 0 / 8 | **9 / 9** |
| Campus iPhone hotspot: normal-run rendered FPS | 8.90 | **15.09** |
| Campus iPhone hotspot: glasses outages recovered | 0 / 9 | **9 / 9** |
| Pixel 5 replay: normal-run FPS | 8.8 | **30.5** |
| Pixel 5 replay: phone-outage recovery (median) | 10.1 s | **4.6 s** |

On-phone gesture inference time (two 300 s runs per build, recognition on), p50/p95:
67/94 → 55/81 ms and 71/93 → 59/82 ms (A → D).

Caveats: Part D retries faster, so it logs more `CONNECT_ERROR` rows per outage; compare
outage recovery, not raw failure counts. Stall counters miss a freeze that lasts to the
end of a run, so Part A's glasses-outage runs are judged by frames and FPS. One Part A
capture (`attwifi-PartA`) has a truncated log line and is analyzed with
`--skip-malformed`. Differences between phones also change the network and scene, so they
are not an isolated phone benchmark. The full tables are in the Part E report.
