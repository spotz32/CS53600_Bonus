# Repeatable Part C sessions

This replaces the legacy 20-run workflow. Nothing starts automatically. Use the
Part C virtual environment (`scripts/Setup-PartC.ps1`) for the commands below,
from the repository root. No device code or model weights are changed by planning
or cross-validation.

## Design

One capture contains **40 streaming baseline runs plus 40 matched phone-inference
runs**. `--repeats 2` creates 160 distinct slots within that capture. A new folder
such as `data/capture 2` starts an independent session for another connection.

| Condition per 40-run block | Runs | Intervention |
|---|---:|---|
| Normal | 10 | No deliberately introduced fault; natural faults still count |
| Repeated Wi-Fi outages | 10 | 3 outages, at 60/80/100 s, each lasting approximately 5 s |
| Variable packet loss | 10 | Five shuffled 18-second levels: 1/3/5/10/20%, from 30 to 120 s |
| Both | 10 | The same loss schedule with the same three Wi-Fi outages |

Each Wi-Fi condition allocates four runs to glasses only, three to phone only,
and three to both. ADB commands for both devices occur sequentially, so actual
actions can differ by command latency. Requested and acknowledged actions are
logged. The last 90 seconds of the default 210-second run observe recovery.
Each 40-run block lasts 140 planned minutes; a full 80-run capture takes 280
minutes plus setup/recovery and breaks. Minimum configurable duration is 150 s
so the intervention schedule and at least 30 s of final recovery fit.

Pair IDs preserve identical schedules, prompt seeds and condition order across
inference off/on. Exact random packet-drop realizations are **not** guaranteed:
netem percentages specify probabilities, and enabling inference changes timing.
Condition order is seeded and shuffled. Repetition 2 reverses the block order
to expose heating, battery and order effects. A fixed scene/motion and the same
gestures in both blocks make comparison more meaningful. Record lighting,
distance, wearer, route and cooling/battery conditions in `Setting`.

## Prepare only (safe to do before connecting devices)

Replace the example metadata with the actual experiment setting:

```powershell
& './Bonus-PartC/scripts/Invoke-Session.ps1' -Action prepare `
  -Capture './data/capture 1' -Repeats 1 -Seed 536 `
  -Scenario office_stationary -Setting 'Office desk; stationary; same lighting and gesture distance' `
  -Network PAL3.0 -Route 'Glasses -> PAL3.0 WLAN -> phone; phone relay -> laptop'
```

This creates only `session.json`; it does not invent raw captures. Existing
folders cannot be overwritten. Use another capture folder for another network,
location, participant, schedule or seed. Do not describe a 5 GHz WLAN as cellular
5G. If using a phone hotspot, label it `phone-hotspot-5G-backhaul` and record that
the local video does not traverse cellular unless it actually does.

## Real loss injection prerequisite

Stock Android Wi-Fi controls do not inject a specified packet-loss probability.
The runner uses Linux `tc netem` on a **dedicated interface in the actual video
path**, typically on a controlled Linux router/bridge. It must be manageable
through an independent connection throughout both devices' Wi-Fi outages. Do
not put the injector only on the laptop relay path when studying glass-to-phone
transport. One egress interface shapes one direction: document which direction.

Before running, set `loss_backend` in the prepared `session.json`, for example:

```json
{"tc_prefix": ["ssh", "experiment-router", "sudo", "-n", "tc"], "interface": "veth-video"}
```

Provision that real routing/bridge topology and SSH/sudo access separately.
`veth-video` is a placeholder, not an interface created by this project. `tc_prefix`
is a trusted command argument list. The interface must initially have no qdisc
other than `noqueue`; the runner refuses existing shaping rather than replacing
it. It adds its own handle `536:`, changes loss levels, records `tc -s` output,
then deletes only its own qdisc. Missing tools, permissions or backend fail
before capture. Use an isolated network you control for this experiment.
PAL3.0 access may prevent inserting a bridge: document that limitation and use
a controlled topology for the loss study, with separate unmodified field trials.

Configured percentages are not measured end-to-end loss. Review the saved
qdisc drop counters and transport behavior; TCP retransmissions can manifest
as delay/stalls rather than missing frames. Cleanup attempts both Wi-Fi restores,
loss removal and log collection even if another cleanup action fails. If management
is lost, inspect the recorded restoration error and remove the owned qdisc on the
injector before any new experiment. No claim of hardware-tested injection is made.

## Execute later — these commands start captures

Keep USB debugging authorized on both devices. Install the current Part A apps
beforehand; the runner restarts sender/receiver, verifies advancing frame counts,
and toggles phone inference for each slot. It does not build or install apps.
The phone address must remain stable across reconnects. A laptop Part B server
is not needed for phone inference. USB is instrumentation, not the video path.

```powershell
& './Bonus-PartC/scripts/Invoke-Session.ps1' -Action run `
  -Capture './data/capture 1' -PhoneIp 'ACTUAL_PHONE_IP'
```

Optional `-PhoneSerial`, `-GlassesSerial`, `-Interface` select devices and the
laptop interface counter. Wi-Fi faults are automatic, including phone-only and
both-device faults. HTTP monitoring can become unavailable during phone outages;
the device CSVs and buffered predictions provide additional observations.

If no loss injector is available, explicitly select only the normal and Wi-Fi
conditions using the Python CLI:

```powershell
& './Bonus-PartC/.venv/Scripts/python.exe' -m partc.sessions run `
  --root './data/capture 1' --phone-ip 'ACTUAL_PHONE_IP' --conditions normal wifi
```

This executes 40 of the 80 slots (20 per inference mode) and leaves loss slots
pending. It does not count as a complete 80-run session. WSL may have netem but
cannot impair hotspot traffic that bypasses its Linux network stack. If adding
WSL routing changes the video path, prepare a new capture and rerun matched
baseline conditions on that path rather than comparing different topologies as
though they were identical.

In another terminal, start this prompt command at the beginning of **each run**:

```powershell
& './Bonus-PartC/scripts/Invoke-Session.ps1' -Action prompt -Capture './data/capture 1'
```

Use the same verified gesture procedure even during inference-off runs to match
motion/content. Prompts cover 11 gestures, unknown and no-hand, twice in seeded
order. Press Enter only when the pose is actually correct; skip incorrect poses.
Unverified instructions are never ground truth. Operator delays can exhaust the
run; the audit flags incomplete label coverage. The default 210 s allows 156 s
of holds/transitions plus operator response time. Real label coverage and latency
are necessary to study recognition quality; merely enabling inference measures
load, not accuracy. Run the prompts while another person wears the glasses if
possible. Field captures do not automatically create landmark training datasets;
use Part B collection for the independent cross-validation dataset.

To cancel, create `cancel.request` in the capture folder or use Ctrl+C. The runner
restores faults and finalizes the active capture. Remove `cancel.request` only
when ready to resume. Reissuing `run` skips only fully completed slots; incomplete
attempts are retained and stop execution. Inspect them and use a new capture for
retries; no failed attempt is relabeled as success. An abrupt OS/process kill may
leave `Bonus-PartC/session.lock` or active-run state: verify no process is running,
restore devices/injector and finalize logs before clearing stale state. Never run
legacy capture launchers concurrently. Once execution starts, editing the plan
is rejected on resume.

## Analyze and audit actual data

```powershell
& './Bonus-PartC/scripts/Invoke-Session.ps1' -Action analyze -Capture './data/capture 1'
& './Bonus-PartC/.venv/Scripts/python.exe' -m partc.field_audit `
  --roots './data/capture 1' './data/capture 2' --output './data/field-audit.json'
```

Raw attempts, device logs, endpoint errors, clocks, model hash, code revision and
fault events remain under each capture's `raw/`. Tables are under `processed/`;
PNG/PDF plots are under `figures/`. Back up whole capture folders; raw data is
Git-ignored, not disposable. `session_progress.json` lists incomplete slots;
`validation.json` checks trace structure. `session_runs.csv` joins planned
conditions to measured outcomes. `paired_inference_effect.csv` and its figure
report on-minus-off differences for matched completed runs. Missing measurements
stay missing. Scenario/network summaries separate runtime and disruption method.

Compare throughput, displayed FPS, jitter, stalls/failures, reconnect time,
phone display latency, inference p50/p95, observed prediction rate, macro F1,
unknown rejection, no-hand false detection, stability and stable-correct latency.
Observed prediction rate is a lower bound if monitoring drops events. End-to-end
latency is reported only when clock uncertainty permits it. The session audit
does not certify physical context or trace truth; those require review.

## Repeated grouped k-fold model validation (offline)

Five folds with seeds 536/537/538 is the default. Need at least five independent
real recording groups, preferably with every class represented in each group.
Seeds vary folds and forest randomness; they do not create new independent data.
Collect more diverse sessions rather than splitting neighboring frames randomly.
Use participant grouping for an unseen-person claim; it requires at least five
participants. Lower `--k` to 3 if only three independent development groups exist,
and explicitly report the smaller study. Keep a final test group untouched.

```powershell
& './Bonus-PartC/.venv/Scripts/python.exe' -m partc.cross_validation `
  --data './project B/data/raw' --output './data/capture 1/cv-sessions' `
  --k 5 --seeds 536 537 538 --threshold 0.5 --exclude-group p01/s01
# For unseen-person generalization use a NEW output and --group-by participant.
```

Choose the deployed threshold before CV (replace 0.5 with that fixed value).
Do not select the best seed/threshold from these scores and call it unbiased
test accuracy. Hyperparameter/threshold selection needs nested CV or an untouched
final test. Synthetic derivatives stay with their source session and appear only
in training. Validation uses real frames. Output includes exact fold membership,
data hashes, per-class precision/recall/F1, confusion matrices, unknown rejection,
false rejection, out-of-fold predictions, training time, batch throughput,
single-frame classifier p50/p95 and fold figures. Outputs cannot overwrite prior
validation. No deployed model is replaced.

These timings measure the Python forest on the host, not the complete Android
recognition pipeline. Field timing measures deployment behavior. No-hand frames
without landmarks need the field evaluation; session CV cannot establish
unseen-person or unseen-network performance by itself. Report per-fold spread,
per-class weaknesses and missing classes; reused folds are not independent
samples for confidence intervals.
