# Part C requirement mapping

Source: `Instructions_Registration/cs536-bonus-smartglass.pdf`, section 4,
“Performance Evaluation in the Wild,” page 3. Read directly from the supplied PDF.

| Assignment requirement | Implementation and evidence | Still required from field study |
|---|---|---|
| Multiple use scenarios in lab/office/campus/home over different wireless networks, including PAL3.0 and 5G | Each session requires `scenario`, `setting`, `network_type`, `actual_video_route`; independent capture folders preserve different connections. `partc.field_audit` aggregates real completed runs across selected folders. | Perform actual field scenarios/networks; verify PAL3.0 and the meaning of 5G. Four fault conditions at one desk are not four field scenarios. 5 GHz Wi-Fi and a local hotspot are not cellular video measurements. |
| At least 10 runs per use scenario, each at least 30 seconds, typically 1–5 minutes | 80 unique slots per repetition, 210 seconds each by default. Ten runs in each fault condition per inference mode. Duration checks and completion receipts exclude failed/partial/early attempts. Audit counts by declared use scenario. | Complete the runs; validate physical scenario labels. Do not count copied traces or partial attempts as repetitions. |
| More than one hour total experiment time | One 40-run block plans 140 minutes; full session plans 280 minutes. Audit totals measured durations of qualifying completed runs. | Planned time is not measured time; actual qualifying total must exceed 3600 seconds. |
| Part A throughput uplink/downlink, latency, failure, stalls, jitter | Existing collector records device CSVs, interface counters, frame events, clocks and endpoint failures. Analysis produces payload throughput, directional interface Mbps, rendered FPS, receive-to-display latency, clock-qualified capture-to-display latency, stalls, jitter and reconnection/failure metrics. | Keep both USB links connected; inspect missing metrics and clock uncertainty. Whole-interface counters include non-video traffic. Endpoint errors are not automatically video failures; separate counters remain available. |
| Part B user experience and application-specific KPIs | Phone inference is enabled for the second matched block and confirmed before capture. Verified prompts score gesture F1, confusion/per-class metrics, unknown rejection, no-hand false detections, stability and stable-correct latency. Inference p50/p95 and observed prediction rate measure responsiveness. Paired tables/figures compare on/off streaming overhead. | Follow and visually verify prompts for all labels, including unknown and no-hand. Merely enabling inference cannot establish accuracy. Review synchronization and losses in monitoring. |
| Save all raw traces for every experiment | Separate capture roots retain `raw/RUN_ID` configs, device identity, model hash, code revision, clocks, endpoint errors, events, CSV logs and result files. Recollection preserves previous copies. Fault schedules and executed-plan hash preserve the intended protocol. | Back up folders outside Git. Retain failures and notes. Recovery after a killed process may require operator intervention. |
| Processing scripts in `Bonus-PartC` | All new session orchestration, audit, k-fold code and PowerShell launcher reside under `Bonus-PartC`. | Include them in the submitted repository/archive. |
| Analyze traces and plot results for presentation/report | Existing throughput/latency/stall/gesture PNG/PDF figures plus paired inference-effect figures; CSV summaries separate runtime and fault condition. CV produces fold plots and per-class/confusion reports. | Run analysis on real traces and interpret the plots in the report/presentation; explain missing observations and limitations. |
| Save completed code with tag `BONUS-PartC` | Documentation identifies this final submission step. No tag is made for an unperformed field study. | Create/publish the tag when the real study and analysis are complete. |

## Additional requested experiments

`partc.sessions` generates ten runs per condition, both inference modes, with
matching pair IDs, schedules and prompt order. Three 5-second outages per stress
run exercise glasses only (4), phone only (3), and both (3). Loss uses shuffled
1/3/5/10/20% probabilities; combined runs overlay outages. Normal means no
deliberate fault, not a promise of flawless connectivity. Each repeated session
uses new IDs. Seeds reproduce planning, not the exact physical network outcome.

`partc.cross_validation` adds a model-limitation experiment beyond Part C's
minimum: 5-fold stratified group splits with three configurable seeds. Original
sessions and synthetic descendants never cross train/test boundaries. Test folds
contain real frames only. Training-class absence fails with an explanation;
test-class absence is reported. Choose session grouping for new-recording
generalization or participant grouping for new-person generalization. Reserve
final holdouts with `--exclude-group`. It evaluates retraining the model recipe,
not the existing deployed weights. Never treat extra seeds as new participants.

## Recommended focus and interpretation

1. Prioritize genuine field diversity over simply adding more runs in one room.
   Include motion, distance, lighting, different wearers and network routes in
   separate well-described sessions. Keep paired runs comparable within a session.
2. Keep network reliability, recognition accuracy and inference overhead separate.
   Report both failure rates and valid-sample latency; a low latency among the
   surviving frames can hide long outages. Retain counts of unavailable samples.
3. Use a controlled network for loss injection. Existing Android devices need no
   new app changes, but an external Linux router/bridge is an explicit hardware/
   topology prerequisite. Measure the affected direction and qdisc drop counts.
   The runner does not assert that netem probability equals observed TCP loss.
4. Keep a final untouched test session/person. If selecting threshold, forest size
   or other hyperparameters based on CV, use nested validation or a final held-out
   test rather than reporting the best exploratory fold/seed.
5. Record thermal/battery state and breaks in notes; each block lasts over two
   hours. Alternating block order across repetitions helps reveal order effects,
   but it does not eliminate all confounding. Review per-run and per-condition
   results rather than treating every frame as an independent statistical sample.

**Completion status:** software support and offline tests can be verified without
devices. The assignment's empirical requirements cannot be honestly marked met
until actual captures, labels, network coverage and plots have been reviewed.
