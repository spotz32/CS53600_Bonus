# Part C: repeatable field evaluation and model validation

The current workflow prepares **40 streaming runs plus 40 matched phone-inference
runs**, repeatable under `data/capture 1`, `data/capture 2`, etc. Each 40-run block
has ten normal, ten repeated Wi-Fi outage, ten variable packet-loss, and ten
combined runs. Wi-Fi targets glasses, phone, and both. Preparation never starts
captures. Existing raw attempts are preserved.

- [Commands, loss-injector setup, analysis and grouped k-fold validation](docs/SESSION-WORKFLOW.md)
- [Assignment requirement mapping and remaining field work](docs/PART-C-REQUIREMENTS.md)
- [Raw event schema](docs/LOGGING-SCHEMA.md)

Use `scripts/Invoke-Session.ps1 -Action prepare` to create a plan with actual
setting/network metadata. Only `-Action run` starts devices/captures. A usable
Linux `tc netem` interface on the actual video path is required for the loss
conditions; stock Android Wi-Fi toggling cannot implement a known loss rate.

Offline model validation uses `python -m partc.cross_validation`: default 5 folds,
three seeds, recording groups kept together, synthetic data excluded from test
folds, per-class scores, confusion matrices and classifier timing. It does not
replace the deployed model or substitute for field measurements.

The current dataset also supports the paired five-seed study through
`scripts/Start-KFoldStudy.ps1 -Output <new-directory>`. It waits for active capture
controllers, audits augmentation provenance, exact cross-session duplicates and
class coverage, then runs original-only and augmented-training experiments with
the same seeds 536–540 and four development-session folds (40 fits total).
Validation uses only originals; all derivatives of the held-out session are
excluded from training. `p01/s01` stays excluded, and threshold 0.55 is fixed from
prior work. This is exploratory: that session has already been evaluated and the
threshold was previously selected using these development sessions.

The terminal shows a live bar, elapsed time and estimated remaining time. Each
fold writes checkpoints; `progress.json` reports waiting/running/completed/failed
state. Final outputs include per-class scores, paired per-session/per-seed tables,
timing, plots and `REPORT.md`. Existing outputs are never overwritten. A stopped
study retains checkpoints. `--reuse-from PREVIOUS_STUDY` can reuse complete folds
in a new output directory after matching the data hashes, study settings and
phone evaluator source hashes. Partial folds are recomputed. `--seed-count`
controls the seed count; five is the default. Preserve the original directory.

For actual phone classifier timing, run `python -m partc.paired_validation` with
`--phone-serial SERIAL --data "../project B/data/raw" --output NEW_DIRECTORY`.
The host trains each fold, exports it, and sends only original validation features
to a separate Android ART benchmark using the production `GestureForest.predict`.
No installed model weights are replaced. The phone runs 500 warmup predictions,
then three shuffled passes over every validation sample. Per-sample nanoseconds,
probabilities, parity checks, p50/p95, battery and thermal snapshots are retained.
Computer training and phone inference appear in the progress terminal. Keep USB
connected and avoid other phone workloads. Stop the live receiver before this
isolated benchmark; restart the app afterward if needed.

`phone_*` metrics measure the real phone's classifier execution through
`app_process`, not the foreground receiver or full camera/landmarker pipeline.
Input features are normalized on the host. USB transfer, model loading and
warmup are excluded from timed windows. The exporter must match host probabilities
within 1e-10 on every validation sample or the study stops. Models and features
are retained in each fold's `phone/` directory; remote scratch files use a unique
`/data/local/tmp/partc-kfold-*` directory and never replace application assets.

Run software checks:

```powershell
& './Bonus-PartC/.venv/Scripts/python.exe' -m pytest './Bonus-PartC/tests' -q
```

The older `partc.batch`, `Start-PlannedRun.ps1`, `config/run-plan.json` and legacy
20-run guide are retained for prior experiments only. They do not implement the
new 80-run study. Do not mix those launchers with an active session.

Code preparation is not completion of Part C: real field traces, verified gestures,
multiple settings/networks, reviewed figures and the final `BONUS-PartC` Git tag
are still required. No captures or field results were generated during implementation.
