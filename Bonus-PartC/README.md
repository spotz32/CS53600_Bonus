# CS 536 Bonus Project — Part C: performance evaluation in the wild

Part C is the field-measurement harness for Parts A and B. It:

- plans and runs repeatable field sessions against the Part A apps: normal streaming,
  scheduled Wi-Fi outages on the glasses, the phone or both, and gesture-prompt runs that
  score Part B's on-phone recognition;
- saves every raw trace (frame events, device CSVs, interface counters, run metadata);
- analyzes the traces into throughput, frame rate, stalls, jitter, latency, failures,
  outage recovery and gesture KPIs, with tables and figures;
- runs the grouped k-fold validation of the Part B classifier.

This folder is self-contained: the Part A apps under test are in `partA/`, and the Part B
feature code used by the k-fold study is in `partB/src/`. Git tag: **`BONUS-PartC`**.

---

## 1. Run it manually (any OS, no PowerShell scripts)

### 1.1 What you need

| Item | Details |
|---|---|
| Python | **Python 3.11, 64-bit** (3.10–3.12 work) |
| Android build tools (field runs only) | Android Studio with **Android API 37**, **Build-Tools** and **Platform-Tools** (`adb` on your `PATH`), installed with **Tools > SDK Manager** |
| Devices (field runs only) | INMO Air 2 glasses and an Android 8.0+ phone (tested on Samsung, OnePlus and Pixel 5), both connected by USB, on one Wi-Fi network without client isolation |

Analysis, validation, k-fold and the unit tests need no devices.

### 1.2 Install the harness

From `Bonus-PartC`:

```text
# Windows
py -3.11 -m venv .venv
.venv\Scripts\python -m pip install -e .[dev]

# macOS / Linux
python3.11 -m venv .venv
.venv/bin/python -m pip install -e ".[dev]"
```

This installs pandas, NumPy, scikit-learn, matplotlib, seaborn, psutil, requests and
pytest. The examples below use the Windows path `.venv\Scripts\python`; on macOS/Linux
use `.venv/bin/python`.

Check it: `.venv\Scripts\python -m pytest -q` (53 tests, no devices).

### 1.3 Prepare the devices and install the apps under test

The system under test is Part A, in `partA/`. Follow **Sections 1.2–1.5 of
`Bonus-PartA/README.md`** from inside `Bonus-PartC/partA`. In short:

1. **Phone:** Developer options (tap **Build number** seven times) and **USB debugging**
   on. On Samsung also turn off **Settings > Security and privacy > Auto Blocker**.
2. **Glasses:** ADB enabled in **Settings > My Glasses**; accept the debugging prompt.
3. `adb devices -l` lists both as `device`.
4. For gesture runs, copy `gesture_forest.bin` from the submitted `Bonus-PartB.zip`
   (`Bonus-PartB/partA/phone-receiver/src/main/assets/gesture_forest.bin`; a custom
   model too large for Git) into `partA/phone-receiver/src/main/assets/`.
5. Build and install, from `Bonus-PartC/partA`:

   ```text
   gradlew.bat assembleDebug          (./gradlew on macOS/Linux; JAVA_HOME = Android Studio's jbr)
   adb -s PHONE_SERIAL   install -r phone-receiver/build/outputs/apk/debug/phone-receiver-debug.apk
   adb -s GLASSES_SERIAL install -r glass-sender/build/outputs/apk/debug/glass-sender-debug.apk
   adb -s GLASSES_SERIAL shell pm grant edu.purdue.cs536.smartglass.sender android.permission.CAMERA
   ```

6. Start streaming (phone first, then glasses) as in Part A Section 1.6. Use
   `--ez recognition_enabled true` on the phone for gesture runs.

### 1.4 Plan, run and analyze a field session

**Plan** (touches no device; writes `data/my-capture/session.json` with every run, its
outage schedule and gesture prompt order):

```text
.venv\Scripts\python -m partc.sessions prepare --root data/my-capture --setting "Office, seated, overhead light" --network "Laptop hotspot (5 GHz)" --route "glasses -> phone -> laptop over Wi-Fi" --scenario my_scenario --duration 150 --repeats 1 --seed 536
```

Add `--run-ids r01-normal-01-none r01-wifi-01-none ...` to plan only specific runs.

**Run** (records every planned run and switches device Wi-Fi off and on for outage runs;
apps from Section 1.3 must be installed and streaming):

```text
.venv\Scripts\python -m partc.sessions run --root data/my-capture --phone-ip PHONE_IP --phone-serial PHONE_SERIAL --glasses-serial GLASSES_SERIAL
```

Useful options: `--conditions normal wifi` to run only some conditions, `--runtimes none`
or `phone` (recognition off/on), `--expected-ssid NAME` to stop if a device is on the
wrong Wi-Fi. A session that stops part-way resumes when you run the same command again;
finished runs are never overwritten.

**Gesture runs:** in a second terminal, once the run has started, show the prompts and
record ground truth:

```text
.venv\Scripts\python -m partc.sessions prompt --root data/my-capture
```

**Analyze** (no devices):

```text
.venv\Scripts\python -m partc.sessions analyze --root data/my-capture
```

This writes `processed/` (run summaries, throughput time series, disruption intervals,
gesture scores), `figures/` and `validation.json` inside the capture folder. If a capture
has a truncated log line, add `--skip-malformed`: the bad lines are left out and listed in
`processed/skipped_malformed_records.csv`; raw files are never changed.

### 1.5 Classifier k-fold study (no devices)

Runs 5 seeds × 5 held-out sessions, once on original frames only and once with augmented
training data, using Part B's recorded landmark data (kept out of Git, available on
request):

```text
.venv\Scripts\python -u -m partc.paired_validation --data ../Bonus-PartB/data/raw --output data/my-kfold --jobs 6 --k 5
```

Results: `REPORT.md`, `paired_seed_scores.csv`, per-fold metrics and plots. Expect 20–60
minutes.

---

## 2. Optional: PowerShell scripts for Windows

These wrap the commands above on Windows (default Android Studio and SDK locations).
If PowerShell refuses to run scripts: `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned`.

```powershell
.\Install-PartC.ps1                         # .venv + harness, then builds the Part A apps (-SkipAndroid: Python only)
.\partA\scripts\Start-PartA.ps1             # find devices, build, install, start streaming (-Recognition for gesture runs)

.\scripts\Invoke-Session.ps1 -Action prepare -Capture .\data\my-capture `
    -Setting "Office, seated" -Network "Laptop hotspot (5 GHz)" `
    -Route "glasses -> phone -> laptop over Wi-Fi" -Scenario my_scenario -Duration 150
.\scripts\Invoke-Session.ps1 -Action run -Capture .\data\my-capture -PhoneIp PHONE_IP `
    -PhoneSerial PHONE_SERIAL -GlassesSerial GLASSES_SERIAL
.\scripts\Watch-GesturePrompts.ps1 -Capture .\data\my-capture     # second window, gesture runs
.\scripts\Invoke-Session.ps1 -Action analyze -Capture .\data\my-capture [-SkipMalformed]

.\scripts\Start-KFoldStudy.ps1 -Output .\data\my-kfold -Data ..\Bonus-PartB\data\raw -K 5
```

---

## 3. File structure

```text
Bonus-PartC/
├── README.md
├── Install-PartC.ps1            (optional) Python + Android install
├── pyproject.toml, requirements*.txt
├── src/partc/
│   ├── sessions.py              plan / run / prompt / analyze a field session
│   ├── runcontrol.py, collector.py, adb.py   start runs, pull device logs and counters
│   ├── disruptions.py           scheduled Wi-Fi outages (and optional netem loss)
│   ├── prompts.py               gesture prompts and ground truth
│   ├── metrics.py, analysis.py  KPIs, tables and figures
│   ├── validation.py, field_audit.py, schema.py   trace checks and audits
│   ├── cross_validation.py, paired_validation.py  grouped k-fold study of the classifier
│   └── phone_benchmark.py, batch.py, cli.py
├── scripts/                     (optional) PowerShell wrappers: Invoke-Session, Watch-GesturePrompts,
│                                Start-KFoldStudy, Start-NormalOnly, Analyze-PartC, ...
├── config/                      scenario and run-plan definitions
├── android/                     phone-side classifier timing benchmark
├── partA/                       copy of the Part A apps under test
├── partB/src/                   copy of the Part B feature code (k-fold study)
├── processed/, figures/         results of the first 20 legacy field runs
├── tests/                       53 unit tests
└── data/                        field captures and raw traces (kept out of Git, see Section 4)
```

Each capture folder in `data/` holds `session.json` (the plan), `raw/<run_id>/` (all raw
traces for one run), `processed/`, `figures/` and `validation.json`.

---

## 4. How this meets the assignment, and results

| Requirement (PDF, Part C) | What was done |
|---|---|
| Multiple use scenarios and networks | Laptop Windows hotspot (Pixel 5, Ethernet uplink; later OnePlus with AT&T Wi-Fi uplink), campus building on an iPhone 5G hotspot (OnePlus), and a glasses-in-another-room setting. PAL3.0 blocks device-to-device traffic (client isolation, see `Bonus-PartE/evidence/pal30-feasibility.json`), so no PAL3.0 streaming result is claimed. 5G is backhaul; the video stays on local Wi-Fi |
| 10+ runs per scenario, each ≥ 30 s | 40 runs of 210 s (first capture), 10 runs of 150 s on the laptop hotspot, 10 runs of 150 s on the iPhone hotspot: 60 qualifying runs |
| More than 1 hour in total | 190.2 measured minutes in the baseline captures (Part D and gesture runs extra) |
| Streaming metrics: throughput (up/down), latency, failures, stalls, jitter | Per-run uplink/downlink and payload Mbps, frame rate, stall count and duration, inter-arrival jitter, receive-to-display latency, connection failures and outage recovery time |
| AI app (Part B) KPIs | Gesture accuracy and per-class F1 against prompted ground truth, prediction rate, and on-phone inference time p50/p95 |
| Save all raw traces | Every run's events, device CSVs, counters and metadata are kept under `data/<capture>/raw/`. They are kept locally (gigabytes) and available on request, as the PDF allows |
| Processing scripts in `Bonus-PartC` | All collection, analysis and validation code is in this folder |
| Results in figures | `figures/` here, each capture's `figures/`, and the final report figures in `Bonus-PartE/figures/` |

**Main findings (Part A baseline):**

- Normal runs: 8.8 FPS against a 10 FPS target, 1.33 Mbps, no stalls, about 19 ms jitter
  and 10 ms receive-to-display. Turning on-phone inference on did not lower the frame rate.
- **Glasses Wi-Fi outage: video froze and never recovered (0 of 24 outages).** The phone
  kept waiting on a half-open socket and the sender's watchdog hung.
- Phone Wi-Fi outage: video came back a median 10.4 s after Wi-Fi returned, because of
  long reconnect backoff and restarting at the lowest quality tier.
- These problems are what Part D fixes.
- Classifier k-fold (six sessions, 5 seeds × 5 folds): mean pooled macro F1 0.814 on
  original frames, 0.834 with augmented training (+0.020).

**Limits:** loss injection (`tc netem` on a Linux bridge) is supported but no loss runs
were completed in the field. Interface byte counters on the glasses reset when Wi-Fi is
toggled, so payload Mbps is used during outages. Camera-to-display latency needs
synchronized clocks and is reported only where available.
