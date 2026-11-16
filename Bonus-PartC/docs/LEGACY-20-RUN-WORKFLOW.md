# Part C: 20-run collection and analysis

**Current scope: Part A streaming only. Part B can be unfinished or absent.** Recognition is not polled or required to complete a run; no gesture data collection is needed.

The requested allocation is **10 normal runs, 5 Wi-Fi outage runs, and 5 severe disruption runs**. The tools and plan are prepared; no experiment measurements have been fabricated. `config/run-plan.json` allocates all 20 unique IDs. Each run lasts 210 seconds (3.5 minutes), giving 4,200 seconds / 70 planned minutes. Failed/partial attempts remain in the dataset and do not automatically count as completed experiments.

The original course scenario plan is preserved in `config/course-scenarios.json`. The handout asks for multiple use scenarios/networks, at least 10 runs per scenario, and more than one hour. This custom 10/5/5 condition plan alone does not demonstrate that requirement. Record actual setting/network for every run and add repetitions if needed. There is no claim that 5G backhaul carries the local video traffic.

## What each group does

| Group | IDs | Count | Intervention |
|---|---|---:|---|
| Normal | `normal-01` through `normal-10` | 10 | Ordinary use, no deliberate fault |
| Wi-Fi outage | `wifi_outage-01` through `wifi_outage-05` | 5 | At 60 s disable glasses Wi-Fi; restore at 80 s |
| Severe disruption | `severe_disruption-01` through `severe_disruption-05` | 5 | At 60 s apply the specified fault; restore at 100 s |

Severe streaming disruptions are: weak signal (run 1), sender stop/restart (runs 2 and 5), 40-second glasses Wi-Fi outage (run 3), and repeated glasses Wi-Fi disconnects (run 4). Use a safe stationary location for weak signal. For repeated disconnects, use 5-second off/on cycles from 60 to 100 s and mark the full period plus individual outages if practical. Restore the original network afterward. Record the actual method and durations. Do not claim measured packet-loss percentages unless independently measured.

Keep camera rotation, image motion, route, and environment comparable. Show the same scene or move the glasses along the same safe route. Pair stress runs with normal runs in the same setting. No pose classification is needed. For sender interruption, stop/restart video in the glasses app at 60/100 s. Mark actual start/end when you perform the action, even if timing differs from the plan. Observe recovery for the rest of the run.

## Start a run

Start Part A first with both USB-authorized devices and a shared Wi-Fi network:

```powershell
& ".\project A\scripts\Start-PartA.ps1" -SkipBuild -NoRecognition
```

Part C evaluates the phone's Part A `/status` endpoint and collects sender/receiver CSV logs. No classifier or laptop Part B server is needed. Keep recognition off to avoid adding inference load to the streaming baseline. Keep both USB devices connected for logs, interface counters, and clock estimates during Wi-Fi outages. USB is for instrumentation; video still traverses Wi-Fi. Missing measurements are reported unavailable.

If needed, set up Part C once:

```powershell
& ".\Bonus-PartC\scripts\Setup-PartC.ps1"
```

Use the actual phone IP and actual environment, network, and route:

```powershell
& ".\Bonus-PartC\scripts\Start-PlannedRun.ps1" `
    -RunId normal-01 `
    -PhoneIp "192.168.137.219" `
    -Setting "Office desk; stationary; overhead lighting" `
    -NetworkType other `
    -ActualVideoRoute "Air2 -> Windows hotspot WLAN -> phone; phone -> laptop relay"
```

Use `wifi_outage-01` or `severe_disruption-01` for those groups. Serial numbers are discovered dynamically. Supply `-PhoneSerial` / `-GlassesSerial` if multiple devices are connected. The launcher refuses to overwrite an existing run ID. For a failed attempt, retain its folder and use `Start-Run.ps1` with a new ID (for example `wifi_outage-01-retry01`) and the same scenario/method. The progress report distinguishes the 20 named slots from extra attempts.

## Disruption markers

No gesture prompts are required. Watch the raw video on the phone and laptop; moving the glasses or covering/uncovering their camera briefly can confirm that a view is live rather than frozen. Avoid confusing intentional scene changes with network outages.

At the moment a fault starts, mark it in another terminal, using the method from the plan:

```powershell
& ".\Bonus-PartC\scripts\Mark-Disruption.ps1" -Kind start -Method glasses_wifi_off_20s
# Disable Wi-Fi on the glasses; restore after the planned interval.
& ".\Bonus-PartC\scripts\Mark-Disruption.ps1" -Kind end -Method glasses_wifi_off_20s
```

`start`/`end` markers annotate your actual actions. They do not themselves change Wi-Fi. For severe runs use the method in the plan: `weak_signal`, `sender_interruption`, `glasses_wifi_off_40s`, or `repeated_wifi_disconnects`. Add `-Notes` for details. Do **not** use `Mark-IntentionalPause.ps1` for faults: intentional pause intervals are excluded from stall calculations, whereas disruptions must remain included.

## Finish, inspect, and analyze

After 210 seconds the monitor stops. Finalize each run before starting the next one:

```powershell
& ".\Bonus-PartC\scripts\Stop-Run.ps1"
& ".\Bonus-PartC\scripts\Validate-Dataset.ps1"
& ".\Bonus-PartC\scripts\Check-Requirements.ps1"
& ".\Bonus-PartC\scripts\Analyze-PartC.ps1"
```

`Check-Requirements` reports not-recorded slots, completed/partial/failed outcomes, condition counts, unverified faults, and total measured duration. It evaluates this custom plan; it does not certify the original course scenario requirements. A failed attempt is useful data but cannot be silently turned into a successful slot. Never copy or rename raw attempts to invent repetitions.

Raw configurations, clock estimates, endpoint errors, stream status events and device logs live in `raw/RUN_ID/`. Recollection preserves earlier copies. Keep these logs backed up; they are ignored by Git. Planned slots exist only under `config/`, not as empty or fabricated raw runs.

Outputs include per-run and scenario/network summaries; sender/receiver payload throughput; whole-interface traffic; rendered FPS; stalls, jitter, failures, and reconnection durations; phone receive-to-display latency; and PNG/PDF figures for throughput, latency, and stalls/failures. Gesture/inference reports are omitted for a streaming-only dataset. `processed/disruption_intervals.csv` adds actual disruption duration, unrestored intervals, received frames during faults, and time from restoration to the next received frame. Methods remain separate in the per-run table so different mechanisms are not mistaken for identical network conditions.

Unavailable values remain empty/null. Capture-to-display latency needs acceptable clock estimates from both devices. Clock delta alone is not one-way latency. Endpoint polls are monitoring samples, not evidence of frame delivery. The streaming-only completion gate requires the Part A endpoint to respond and its frame counter to advance. A run containing an outage can still complete; completion is not a claim of flawless video.

Recognition evaluation can be added later with `Start-Run.ps1 -RecognitionRuntime phone` or `laptop`, but it is disabled by default and outside this current 20-run plan.

## Checks and completion

```powershell
& ".\Bonus-PartC\.venv\Scripts\python.exe" -m pytest ".\Bonus-PartC\tests"
```

The software preparation is complete only when checks pass; the field study is complete only after real runs, reviewed plots, and notes exist. Do not create a completed `BONUS-PartC` tag merely because the software builds. Review the original handout's scenario requirements before final submission.
