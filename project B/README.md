# CS 536 Bonus Project — Part B: smart-glasses gesture recognition

Part B consumes the already-working Part A phone relay; it does not fork or replace
Part A. The laptop runs hand-landmark detection and an 11-class learned classifier,
then serves a responsive annotated dashboard that both laptop and phone browsers can
display.

```text
Air 2 camera -> Part A TCP/JPEG -> phone playback + latest-frame MJPEG relay
                                      |
                                      v
                            laptop one-frame buffer
                                      |
                 MediaPipe learned hand-landmark detector
                                      |
              canonical landmarks -> learned Random Forest classifier
                                      |
              rejection + temporal smoothing -> Part B dashboard
                                      +-------> laptop and phone browser
```

## What Part A already provides

Inspection found an Air 2 Android 9/API 28 sender using camera ID 0, NV21 preview,
adaptive JPEG encoding, frame dropping, TCP reconnect/backoff, and a versioned shared
protocol. The Android 14/API 34 phone receiver displays every newest frame and exposes
the same newest JPEG as MJPEG at `/stream` plus health at `/status` (default port
8081). Its `AtomicReference<LatestFrame>` already prevents an unbounded relay queue.

Part B uses only `http://PHONE_IP:8081/stream`. It drains that connection on a
dedicated thread and atomically replaces one encoded frame. Slow inference therefore
drops work instead of building delay. Part B itself required no Part A source change;
the later Part C evaluation instrumentation adds receiver timing events without
changing this stream path. Part A continues to build/run independently.

### Validation status (October 25, 2026)

The native Windows environment installs cleanly on Python 3.11.9; `pip check` is
clean, all 10 included unit tests pass, and the checked-in MediaPipe detector loads.
The live phone relay at 640x480 was consumed through Part B and one unsaved frame was
successfully decoded and passed through the detector. At that instant the detector
reported one hand. The phone was visible through ADB and the relay reported an active
Air 2 sender, although the Air 2 itself was not attached through ADB.

This is interface/detector evidence only. No real gesture dataset or custom classifier
exists yet, so there is no 11-class recognition accuracy, completed 90-second Part B
run, smartphone dashboard verification, or camera-to-result latency claim.

Laptop inference was selected because the verified Air 2 is 32-bit ARM Android 9 and
the phone is already responsible for playback/relay. Adding inference to either APK
would increase Android dependency and performance risk immediately before a demo.
MediaPipe 0.10.33 supplies Windows x86-64 wheels for Python 3.9–3.12; this project
pins it and supports Python 3.10–3.12. Smartphone inference is a reasonable future
optimization after benchmarking the MediaPipe Android Tasks AAR on the OnePlus, but
it is not claimed here.

## Gesture definitions and expected ambiguity

All gestures are static, one-hand, palm roughly facing the camera unless stated:

| Label | Exact definition |
|---|---|
| Open palm | Thumb and four fingers extended and separated. |
| Closed fist | All fingertips curled toward/into the palm; thumb may cross fingers. |
| Thumbs up | Fist with only thumb extended toward image top. |
| Thumbs down | Fist with only thumb extended toward image bottom. |
| Peace / V | Index and middle extended/separated; ring/little curled; thumb tucked. |
| Pointing up | Only index extended toward image top; other fingers curled. |
| OK sign | Thumb and index tips touch/form a loop; middle/ring/little extended. |
| Rock horns | Index and little extended; middle/ring curled; thumb tucked. |
| I love you | Thumb, index, and little extended; middle/ring curled. |
| Three fingers | Index, middle, and ring extended; thumb and little curled. |
| Four fingers | Index through little extended together; thumb curled/tucked. |

These are anatomically distinguishable in landmarks, but OK (tip contact), rock vs
I-love-you (thumb state), and open palm vs four fingers (thumb state) are the likely
confusions under oblique first-person views or occlusion. Thumbs up/down additionally
depend on camera/image orientation; Part A rotation must be fixed before collection.
Do not replace classes based on intuition alone. If the held-out confusion matrix
shows a persistent pair, a visually distinct replacement such as a side-point or
pinch can improve reliability but changes the assignment vocabulary and requires
instructor approval plus recollection.

MediaPipe's canned recognizer documents only Closed Fist, Open Palm, Pointing Up,
Thumb Down, Thumb Up, Victory, and I Love You (plus None). It does not satisfy all 11.
Here MediaPipe provides a learned detector/landmarks; the Random Forest trained by
`train.py` is the learned gesture component. There are no geometric-rule labels.
Direct image classification could learn appearance cues and severe occlusions, but
needs much more first-person imagery and compute and is more sensitive to background.
Landmarks make the small custom data workflow practical while retaining a learned
classifier.

## Exact Windows setup and run commands

For the combined workflow, run `project A/scripts/Start-PartA.ps1`. Recognition now
runs in the phone APK with GPU-preferred MediaPipe and the exported trained forest.
It starts off (pass `-Recognition` to start it on); the phone dropdown and glasses
triple tap control it without a laptop service. Leave it off while collecting data.
Part C reads the phone prediction buffer. The Python dashboard below remains an
optional development tool; it is no longer required for recognition.

After retraining, export the model and rebuild the APK:

```powershell
& ".\project B\.venv\Scripts\python.exe" ".\project B\scripts\export_android.py"
& ".\project A\scripts\Start-PartA.ps1"
```

Android assets include the hand detector, portable forest, and training metadata.
`stream-common` contains the shared Java evaluator and a Python-to-Java parity test.
The current one-session model remains demo-only on both runtimes.

Prerequisites: 64-bit Python 3.11, Part A running, and phone/laptop on the same LAN.
PowerShell quoting below handles both folder names with spaces.

```powershell
Set-Location "C:\Users\gmato\Desktop\CS53600\Bonus"
& ".\project B\scripts\Setup-PartB.ps1"
& ".\project B\scripts\Start-PartB.ps1" -PhoneIp 192.168.43.1
```

The setup downloads Google's MediaPipe `hand_landmarker.task` and prints its SHA-256.
It does **not** create a gesture classifier. Until real data is trained, pressing
Start intentionally displays Model error rather than fake recognition.
`requirements-lock.txt` records the exact Windows package set used for validation;
`pyproject.toml` records the supported direct-dependency ranges.

After training, open `http://127.0.0.1:8000` on the laptop. Determine the laptop's
hotspot/LAN IPv4 with `Get-NetIPAddress -AddressFamily IPv4`, then open
`http://LAPTOP_IP:8000` in the phone browser. Windows may request permission for
Python on a private network. Do not expose this unauthenticated classroom server to
a public/untrusted network.

## Data collection

Collect unknown first (ordinary bent/partial poses, pointing sideways, phone holding,
hand entering/leaving frame), then every known class. Use anonymous participant IDs.

```powershell
$Py = ".\project B\.venv\Scripts\python.exe"
& $Py ".\project B\scripts\collect.py" --phone-ip 192.168.43.1 `
  --participant p01 --session daylight-left --label open_palm --seconds 30 --save-images
& $Py ".\project B\scripts\collect.py" --phone-ip 192.168.43.1 `
  --participant p01 --session daylight-left --label unknown --seconds 30 --save-images
& $Py ".\project B\scripts\collect.py" --phone-ip 192.168.43.1 `
  --participant p01 --session daylight-left --label no_hand --seconds 20 --save-images
```

Repeat all labels across at least five participant/session groups (more participants
is better), both left/right hands, near/mid/far distance, roll/yaw/pitch, indoor and
window lighting, varied backgrounds, motion blur, partial occlusion, and clothing/
skin-tone diversity. Record `multiple_hands` separately for state testing. Inspect
saved images/manifests and remove mislabeled takes by moving the whole take aside;
do not cherry-pick adjacent frames into different splits.

The collector records MediaPipe handedness and raw normalized x/y/z landmarks.
Features subtract the wrist, scale by wrist-to-middle-MCP palm length, rotate that
axis upright, and reflect left hands into right-hand canonical geometry. This removes
translation/scale/in-plane roll/handedness while leaving out-of-plane pose information.
MediaPipe handedness assumes its own input convention; because this pipeline does not
mirror frames, validate the metadata with visible left/right takes before collection.

HaGRID/HaGRIDv2 is a useful optional supplement: its official release includes palm,
fist, like/dislike, peace, one, OK, rock, three, and four-like labels, landmarks,
`no_gesture`, subject IDs, and CC BY-SA 4.0 licensing. It is large (v2 about 1.5 TB),
third-person rather than glasses-mounted, and label definitions must be mapped and
visually audited. It does not eliminate custom first-person collection, particularly
for I-love-you and exact thumb conventions. Preserve attribution/share-alike duties
if derived data or weights are distributed.

## Training and evaluation

To try recognition immediately with one recording session, train a preliminary model:

```powershell
& ".\project B\.venv\Scripts\python.exe" ".\project B\scripts\train.py" --demo-only
& ".\project B\scripts\Start-PartB.ps1" -PhoneIp YOUR_PHONE_IP
```

Open `http://127.0.0.1:8000` and press **Start**. Demo mode still requires all eleven
gesture labels plus unknown examples, but trains on all available samples without
splitting adjacent frames into artificial sessions. The dashboard identifies this
as an unevaluated trial model, and `evaluate.py` refuses to report held-out accuracy
for it. The normal training command below retains its five-group requirement.

Feature version `canonical-xyz-direction-v2` retains the image-relative palm and
thumb directions alongside canonical hand shape, so rotation normalization does
not erase the difference between thumbs up and thumbs down. Existing raw landmark
recordings can be reused; older classifier artifacts must be retrained.

```powershell
$Py = ".\project B\.venv\Scripts\python.exe"
& $Py ".\project B\scripts\train.py"
# Final protocol: s01 untouched test; threshold tuned by rotating validation over s02-s05
& $Py ".\project B\scriptsotating_validation.py" --test-group p01/s01
& $Py ".\project B\scripts\evaluate.py" --model ".\project B\models\gesture_classifier_eval.joblib" `
  --split test --threshold 0.55 --output ".\project Beports\generatedinal_test_s01"  # report once
# Phone demo model: all five sessions
& $Py ".\project B\scripts	rain.py" --demo-only
& $Py ".\project B\scripts\export_android.py"
& $Py -m pytest ".\project B\tests"
```

Evaluation scores only real recordings; synthetic augmentations stay with their
source session for splitting but are never counted as held-out frames.

Training refuses fewer than five recording groups, missing classes, or a split that
lacks any class. It uses whole participant/session groups for 60/20/20-ish
train/validation/test partitions and records group membership beside the model.
Evaluation writes `metrics.json`, `confusion_matrix.csv`, and per-sample predictions.
It reports each class's precision/recall/F1, 11-class macro F1, unknown rejection,
known false rejection, and false hand detections on held-out no-hand recordings.
Choose the threshold on validation data, freeze it, and report test results once.
The displayed `predict_proba` value is called a model score because no calibration
evaluation is performed.

### Results (November 15, 2026)

Data: five real sessions from one participant (`p01/s01`–`s05`, about 150 frames
per gesture per hand-take), each with mirror, exposure (0.65x/1.35x), and ±5°
rotation derivatives kept in `<session>-augmentations/` under the source group.

| Session | Setup | Role |
|---|---|---|
| s01 | Library, user in frame, centered | **untouched test** |
| s02 | Hand only, right side of frame | train / rotating validation |
| s03 | Different environment | train / rotating validation |
| s04 | Fourth setting | train / rotating validation |
| s05 | Fifth setting | train / rotating validation |

**Protocol.** s01 is never used for training or tuning. For each of s02–s05, a
model is trained on the other three (with augmentations) and scored on that
session's real frames (`scripts/rotating_validation.py`). The threshold is chosen
on the pooled validation predictions by a fixed rule: highest all-label macro F1
with unknown rejection ≥ 0.90. The final evaluated model
(`models/gesture_classifier_eval.joblib`) is trained on all of s02–s05 and scored
on s01 exactly once. Evaluation counts real frames only, never augmentations.

Rotating validation (6,475 real frames, pooled) selected **threshold 0.55**:

| Threshold | Accuracy | Macro F1 (11) | Unknown rejected | Known falsely rejected |
|---|---|---|---|---|
| 0.30 | 0.871 | 0.905 | 0.692 | 0.044 |
| 0.40 | 0.855 | 0.899 | 0.786 | 0.086 |
| **0.55** | **0.806** | **0.875** | **0.900** | **0.180** |
| 0.70 | 0.744 | 0.833 | 0.969 | 0.267 |

Per validation session at 0.55 (macro F1, 11 gestures): s02 0.821, s03 0.929,
s04 0.762, s05 0.928. Performance depends strongly on setting.

**Final untouched test (s01, 1,633 real frames, threshold 0.55, run once):**

| Metric | Value |
|---|---|
| Accuracy (12 labels incl. unknown) | **0.943** |
| Macro F1, 11 gestures | **0.965** |
| Macro F1, all 12 labels | 0.945 |
| Unknown rejection rate | 0.921 |
| Known-gesture false rejection rate | 0.045 |
| No-hand false hand detections | 0 / 77 frames |

Per-class F1: three fingers 0.99, thumbs up 0.99, open palm 0.98, OK 0.98, peace
0.98, four fingers 0.98, pointing up 0.97, I love you 0.95, closed fist 0.94,
thumbs down 0.94, rock horns 0.89, unknown 0.75 (precision 0.63). Main errors:
rock horns → unknown (14) / I love you (10); thumbs down → unknown (17).
Reports: `reports/generated/final_test_s01/`, `reports/generated/rotating_validation.json`.

**Interpretation.** s01 (centered, user in frame) is the easiest setting, so the
test score is an optimistic single-setting result; the rotating-validation mean
(macro F1 0.875, range 0.76–0.93) is the better estimate for new settings. s01
was examined in earlier exploratory checks before being designated the test
session, though no model or threshold in this protocol used it. One participant
only: results do not establish accuracy for other users. An earlier single random
split (test s04, threshold 0.40: macro F1 0.797) is superseded by this protocol.

**Phone demo model.** `train.py --demo-only` on all five sessions (63,620 samples,
400 trees), exported to the APK with threshold 0.55. It has no held-out estimate of
its own (all data used); the numbers above describe the same training recipe.
Java/Python parity: 63,620 samples, 0 different predictions. Phone inference: GPU
delegate, about 40 ms per frame on the Pixel 5.

Runtime reports landmark-plus-classifier inference time, achieved recognition update
rate, and 20-update label stability. Inference time is not camera-to-result latency.
For end-to-end latency, synchronize Air 2, phone, and laptop clocks (verify offset and
drift immediately before/after) and propagate capture timestamps through the relay,
or film both a visual event and dashboard with a high-frame-rate external camera.
Part A's current MJPEG headers do not expose capture timestamps, so this repository
does not claim end-to-end latency.

## Runtime states and controls

- **Start** loads both learned assets and connects to Part A.
- **Pause recognition** keeps draining/showing live video but freezes inference in a
  Paused state; **Resume** waits for a fresh frame.
- **Stop** disconnects, closes models, and clears frame/prediction.
- No hand, multiple hands, unknown/rejected, disconnected, and model errors are
  separate states and never count among the 11 gestures.
- Recognition FPS, score threshold, and smoothing window are adjustable live.
- A 1.5-second stale timeout clears smoothing and the old result after frame loss.

## Validation and classroom evidence

Run Part A and Part B for at least 90 seconds while a witness/video establishes the
gesture order:

```powershell
$Py = ".\project B\.venv\Scripts\python.exe"
& $Py ".\project B\scripts\validate_demo.py" --seconds 90
```

Also test left/right hands, low light, deliberate blur, partial occlusion, two hands,
network interruption/recovery, and simultaneous raw Part A phone playback. The JSON
trace records outputs and performance but is not ground-truth evidence by itself.
See `DEMO.md` and `REQUIREMENTS-CHECKLIST.md`. These tests validate Part B only and
do not claim to meet Part C field-study requirements.

## Troubleshooting

- **Model error / hand asset missing:** rerun Setup; check the printed path/hash.
- **Classifier missing:** collect all 12 training labels (11 + unknown), then train.
- **Disconnected:** verify Part A phone `/status` and `/stream` in a laptop browser;
  check client isolation/VPN/firewall and the phone IP/port.
- **Wrong thumb direction/handedness:** stop, correct Part A rotation, verify a saved
  left/right image and its manifest, then recollect rather than mixing conventions.
- **Flicker:** improve held-out data first; then tune validation threshold/smoothing.
- **Increasing lag:** confirm only one Part B process is consuming the relay and inspect
  update rate; this code retains one frame, so delay should not grow in-process.

## GitHub completion gate

Do not tag merely because code builds. After reviewing generated data/artifacts,
tests, evaluation, and hardware evidence:

```powershell
git status
git add -- "project B"
git commit -m "Implement Part B smart-glasses gesture recognition"
git push origin main
git tag -a BONUS-PartB -m "Completed and hardware-validated Part B"
git push origin BONUS-PartB
```

The current repository has uncommitted Part A work owned by the existing project;
the Part B commands intentionally stage only `project B`.

## Primary references

- MediaPipe Hand Landmarker and Gesture Recognizer: <https://ai.google.dev/edge/mediapipe/solutions/vision/gesture_recognizer/python>
- MediaPipe Python package: <https://pypi.org/project/mediapipe/0.10.33/>
- HaGRID official repository/license: <https://github.com/hukenovs/hagrid>
- HaGRID WACV paper: <https://openaccess.thecvf.com/content/WACV2024/html/Kapitanov_HaGRID_--_HAnd_Gesture_Recognition_Image_Dataset_WACV_2024_paper.html>

