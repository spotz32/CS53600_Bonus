# CS 536 Bonus Project — Part B: gesture recognition on the smart-glasses stream

Part B is the AI application built over Part A: **computer-vision hand-gesture
recognition**. It recognizes eleven static gestures (plus "unknown" and "no hand") in
the live glasses video. MediaPipe finds 21 hand landmarks and a trained 400-tree random
forest classifies them.

Recognition runs in two places, both started from this folder:

- **On the phone (main demo).** The trained forest is built into the Part A phone app.
  A full copy of the Part A apps is in `partA/`, so this folder runs Parts A and B
  together with nothing from outside it.
- **On the laptop (optional dashboard).** A Python/Flask app reads the phone's video
  relay and shows predictions, scores and timing.

Git tag: **`BONUS-PartB`**.

---

## 1. Run it manually (any OS, no PowerShell scripts)

### 1.1 What you need

| Item | Details |
|---|---|
| Android build tools | Android Studio with **Android API 37**, **Build-Tools** and **Platform-Tools** (`adb`), installed with **Tools > SDK Manager** |
| Devices | INMO Air 2 glasses and an Android 8.0+ phone (tested on Samsung, OnePlus and Pixel 5), on one Wi-Fi network without client isolation. A laptop or phone hotspot works |
| Python (laptop dashboard, training, tests) | **Python 3.11, 64-bit**. MediaPipe 0.10.33 does not support Python 3.13+ |
| Internet | Needed for the first build and the Python install |

### 1.2 Prepare the devices so the apps can be installed

**Phone (Samsung or any Android phone):** turn on Developer options (**Settings > About
phone > Software information**, tap **Build number** seven times), then **Developer
options > USB debugging**. On Samsung, also turn off **Settings > Security and privacy >
Auto Blocker** (it blocks USB installs) and, on Windows, install the Samsung Android USB
Driver if `adb devices` shows nothing. Connect by USB and accept **Allow USB debugging?**

**Glasses (INMO Air 2):** enable ADB in **Settings > My Glasses** (long-press the temple
twice for the ADB risk page, long-press again for password entry), connect by USB and
accept the debugging prompt.

Check with `adb devices -l`: both must say `device` (the glasses show `model:Air2`). The
steps below call the serials `GLASSES_SERIAL` and `PHONE_SERIAL`.

### 1.3 Download the trained models

The trained models are too large for Git, so they are attached to the **`BONUS-PartB`**
GitHub release: https://github.com/spotz32/CS53600_Bonus/releases/tag/BONUS-PartB
(download in a browser while signed in; the repository is private).

**Submitted ZIP:** these are custom models trained for this project and are too large
for the Git repository, so the submitted `Bonus-PartB.zip` already contains all three
files below at their target paths. If you are using the ZIP, skip this download step.

| File | Put it at | Needed for | SHA-256 |
|---|---|---|---|
| `gesture_forest.bin` (107 MB) | `partA/phone-receiver/src/main/assets/` | recognition on the phone | `894b09b45a95ceb246a8286432f77e776758d2c5872ecb1ecb42540f75b52ae2` |
| `gesture_classifier.joblib` (253 MB) | `models/` | laptop dashboard | `1ecbe443d0ac3ce713b51b8e952d7f094f2a45fc2d63750a25fd69a3183fcf48` |
| `gesture_classifier_eval.joblib` (223 MB) | `models/` | held-out s01 evaluation (`scripts/evaluate.py`, Section 1.7) | `93d336546fb6fceb3cdc51b4583a04c778140ff8fa4351609734e5c6af4dc052` |

`models/hand_landmarker.task` (Google's MediaPipe hand model) is already in the
repository.

### 1.4 Build and install the apps (Part A + on-phone recognition)

From `Bonus-PartB/partA`:

```text
# Windows (cmd)
set JAVA_HOME=C:\Program Files\Android\Android Studio\jbr
gradlew.bat assembleDebug
# macOS / Linux: export JAVA_HOME=<Android Studio>/jbr (macOS: .../Contents/jbr/Contents/Home), then ./gradlew assembleDebug

adb -s PHONE_SERIAL   install -r phone-receiver/build/outputs/apk/debug/phone-receiver-debug.apk
adb -s GLASSES_SERIAL install -r glass-sender/build/outputs/apk/debug/glass-sender-debug.apk
adb -s GLASSES_SERIAL shell pm grant edu.purdue.cs536.smartglass.sender android.permission.CAMERA
```

Both installs must end with `Success`. If Gradle cannot find the SDK, add
`local.properties` with `sdk.dir=<path to your Android SDK>`. Confirm with
`adb -s PHONE_SERIAL shell pm list packages cs536` (and the same for the glasses).

### 1.5 Run live recognition on the phone (the demo)

1. Put the glasses, phone and laptop on the same Wi-Fi. Read the phone's address from
   the receiver screen or `adb -s PHONE_SERIAL shell ip -f inet addr show wlan0`
   (`PHONE_IP`).
2. Start the phone app with recognition on — open **CS 536 Phone Receiver**, set
   **Gesture recognition** to **On** and press **Start receiver**, or:

   ```text
   adb -s PHONE_SERIAL shell am start -n edu.purdue.cs536.smartglass.receiver/.MainActivity --ei stream_port 5000 --ei relay_port 8081 --ez auto_start true --ez recognition_enabled true
   ```

3. Start the glasses app — open **CS 536 Glass Sender**, enter `PHONE_IP` and port
   `5000`, press **Start stream**, or:

   ```text
   adb -s GLASSES_SERIAL shell am start -n edu.purdue.cs536.smartglass.sender/.MainActivity --es host PHONE_IP --ei port 5000 --ei relay_port 8081 --ei rotation 0 --ez auto_start true
   ```

4. Open `http://PHONE_IP:8081/` on the laptop.

The recognized gesture is shown over the live video on the phone and in the browser,
and in green text on the glasses. `http://PHONE_IP:8081/recognition` reports the
runtime, CPU/GPU delegate, score and inference time.

**Runtime control (start / pause / stop):**
- Phone **Gesture recognition: Off / On** dropdown pauses and resumes inference; the raw
  video keeps playing while it is off.
- Triple-tap the glasses' right touchpad (taps within about 0.65 s) to toggle it.
- **Stop stream** / **Stop receiver** stop the apps.

### 1.6 Optional: the laptop dashboard

Set up Python once, from `Bonus-PartB`:

```text
# Windows
py -3.11 -m venv .venv
.venv\Scripts\python -m pip install -r requirements-lock.txt
.venv\Scripts\python -m pip install --no-deps -e .[dev]

# macOS / Linux: python3.11 -m venv .venv, then use .venv/bin/python in the same commands
```

With step 1.5 running:

```text
.venv\Scripts\python -m gesture_app.cli --phone-ip PHONE_IP --relay-port 8081 --port 8000 --recognition-fps 6 --confidence-threshold 0.55 --smoothing-ms 500
```

Open `http://127.0.0.1:8000` and press **Start**. The dashboard shows the label, score,
inference time, update rate and stability, has **Start / Pause / Resume / Stop**, and
lets you change the recognition rate, score threshold and smoothing window live.

### 1.7 Tests, training and evaluation

```text
.venv\Scripts\python -m pytest tests          # 18 unit tests, no devices needed
```

Retraining needs the recorded landmark data in `data/raw/` (4.6 GB, kept out of Git and
available on request):

```text
.venv\Scripts\python scripts\rotating_validation.py --test-group p01/s01        # 5 validation folds, picks the threshold
.venv\Scripts\python scripts\evaluate.py --model models\gesture_classifier_eval.joblib --split test --threshold 0.55 --output reports\generated\final_test_s01
.venv\Scripts\python scripts\train.py --demo-only                              # phone model on all six sessions
.venv\Scripts\python scripts\export_android.py                                 # writes gesture_forest.bin into partA/.../assets
```

After `export_android.py`, rebuild and reinstall the phone app (step 1.4).

**Record more data** (keep step 1.5 running with recognition **off**):

```text
.venv\Scripts\python scripts\collect.py --phone-ip PHONE_IP --participant p01 --session s07 --label open_palm --seconds 30 --save-images
```

Repeat for each label: `open_palm` (Stop), `closed_fist`, `thumbs_up`, `thumbs_down`,
`peace`, `pointing_up`, `ok_sign`, `rock_horns`, `i_love_you`, `three_fingers`,
`four_fingers`, `unknown` and `no_hand`. Mirror, exposure and
rotation copies: `scripts\augment_sessions.py --source s07 --mode exposure` (then
`--mode rotations`).

---

## 2. Optional: PowerShell scripts for Windows

These do Section 1 for you on Windows (default Android Studio and SDK locations).
Device preparation and the model download are still manual. If PowerShell refuses to
run scripts: `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned`.

```powershell
.\Install-PartB.ps1                                  # .venv + packages, hand model check, builds the Part A apps
.\Install-PartB.ps1 -SkipAndroid                     # Python side only
.\partA\scripts\Start-PartA.ps1 -Recognition         # build, install, start both apps with recognition on
.\scripts\Start-PartB.ps1 -PhoneIp PHONE_IP          # laptop dashboard at http://127.0.0.1:8000
.\scripts\Start-Collection.ps1 -PhoneIp PHONE_IP -Session s07   # guided collection of every gesture
```

`Start-PartA.ps1` finds both devices and the phone IP itself and accepts `-PhoneIp`,
`-GlassesSerial`, `-PhoneSerial`, `-Rotation`, `-SkipBuild` and `-Diagnose`.
`Start-PartB.ps1` accepts `-RecognitionFps`, `-ConfidenceThreshold` and `-SmoothingMs`.

---

## 3. File structure

```text
Bonus-PartB/
├── README.md
├── Install-PartB.ps1          (optional) Python + Android install
├── pyproject.toml, requirements.txt, requirements-lock.txt   Python package and pinned versions
├── partA/                     full copy of the Part A apps (see Bonus-PartA) with recognition built in
│   └── phone-receiver/src/main/assets/   gesture_forest.bin (download), gesture_model_metadata.json
├── src/gesture_app/
│   ├── landmarker.py          MediaPipe hand landmarks
│   ├── features.py            canonical hand features
│   ├── model.py, engine.py    classifier loading and the recognition loop
│   ├── smoothing.py           rejection threshold and temporal smoothing
│   ├── source.py              reads the phone's MJPEG relay (newest frame only)
│   ├── web.py, templates/     laptop dashboard
│   ├── data.py, labels.py, augmentation.py, phone_control.py, cli.py
├── scripts/
│   ├── collect.py, Start-Collection.ps1        record labeled landmark data
│   ├── augment_sessions.py                     mirror / exposure / rotation copies
│   ├── train.py, rotating_validation.py, evaluate.py   training and held-out evaluation
│   ├── export_android.py                       export the forest to the phone app
│   ├── validate_demo.py                        record a 90 s demo trace
│   └── Setup-PartB.ps1, Start-PartB.ps1        (optional) Windows helpers
├── models/                    hand_landmarker.task; gesture_classifier*.joblib (download)
├── experiments/s06-home-office/   home-office session experiment and results
├── reports/generated/         held-out evaluation outputs (created by evaluate.py)
├── data/raw/                  recorded landmark data (not in Git)
└── tests/                     18 unit tests
```

---

## 4. Design, settings and results

### Pipeline

```text
Air 2 camera ─► Part A TCP/JPEG ─► phone receiver
                                     ├─► on-phone: MediaPipe hands (GPU, CPU fallback) ─► gesture forest ─► label on phone, browser, glasses
                                     └─► MJPEG relay ─► (optional) laptop: MediaPipe ─► random forest ─► dashboard
```

The laptop path keeps only the newest frame, so slow inference drops frames instead of
adding delay. Part A's streaming path is unchanged; recognition is an add-on that can be
turned off.

### Settings (configured in advance) and runtime control

The assignment requires that the app can be configured in advance and controlled at
runtime (start, stop, pause).

| Setting | Where |
|---|---|
| Recognition on/off at launch | phone dropdown, or `recognition_enabled` launch extra |
| Score threshold (default 0.55), recognition rate (default 6 FPS), smoothing window (default 500 ms) | laptop dashboard, adjustable live, or `gesture_app.cli` options |
| Camera rotation | glasses app field or `rotation` launch extra |

| Control | Phone | Laptop dashboard |
|---|---|---|
| Start | dropdown On / glasses triple-tap | **Start** (loads models, connects) |
| Pause / resume | dropdown Off / On, triple-tap | **Pause** / **Resume** (video keeps playing) |
| Stop | **Stop receiver** | **Stop** (disconnects, clears results) |

No hand, multiple hands, unknown, disconnected and model errors are separate states and
never count as one of the 11 gestures. A 1.5 s stale timeout clears the last result after
frame loss.

### Gestures

| Label | Definition |
|---|---|
| Stop | Thumb and four fingers extended and separated |
| Closed fist | All fingertips curled into the palm |
| Thumbs up / Thumbs down | Fist with only the thumb pointing up / down |
| Peace / V | Index and middle extended, others curled |
| Pointing up | Only the index extended, pointing up |
| OK sign | Thumb and index tips touching; other three extended |
| Rock horns | Index and little extended; thumb tucked |
| I love you | Thumb, index and little extended |
| Three fingers | Index, middle and ring extended |
| Four fingers | Index through little extended; thumb tucked |

MediaPipe's ready-made recognizer covers only seven of these, so a custom classifier is
trained on landmark features (wrist-centered, scaled, rotated upright, left hands
mirrored; palm and thumb direction kept so thumbs up and down stay distinct).

### Results (six sessions, one participant)

Data: six recorded sessions `p01/s01`–`s06` with mirror, exposure and ±5° rotation
copies kept with their source session. s01 is held out from all training and tuning.

- **Rotating validation** (train on four of s02–s06, test on the fifth; 6,964 real
  frames): threshold **0.55** chosen by a fixed rule → macro F1 **0.872**, unknown
  rejection 0.914. Per session 0.76–0.93.
- **Held-out s01** (1,633 real frames, run once): accuracy **0.941**, macro F1 (11
  gestures) **0.965**, unknown rejection 0.906, known false rejection 0.048, 0/77 false
  hand detections on no-hand frames. s01 is the easiest setting, so the rotating
  validation score is the better estimate for new settings.
- **Phone model:** trained on all six sessions (67,508 samples, 400 trees); Java and
  Python give identical predictions on all 67,508 samples. About 40 ms per frame on a
  Pixel 5 GPU.

Limits: one participant only, and camera-to-result latency is not measured end to end
(Part C measures the phone's inference timing in the field).

### References

- MediaPipe Hand Landmarker / Gesture Recognizer: <https://ai.google.dev/edge/mediapipe/solutions/vision/gesture_recognizer/python>
- MediaPipe Python package: <https://pypi.org/project/mediapipe/0.10.33/>
