# Part B requirement checklist

Status legend: **implemented** means code exists; **locally tested** requires a
recorded test command; **hardware verified** requires evidence from the actual
Air 2/phone/laptop path.

- [x] Part A reused through phone `/stream`. Later, recognition was also integrated
  into the Part A phone APK (off by default; dropdown/triple-tap toggle).
- [x] Eleven gesture labels plus separate no-hand, unknown, and multiple-hands states.
- [x] Learned hand detector and trainable learned landmark classifier.
- [x] One-slot frame retention, rate limiting, rejection threshold, temporal smoothing.
- [x] Start, stop, pause-recognition, resume, and pre-use/at-runtime configuration.
- [x] Laptop/phone-browser responsive dashboard with annotated live feed and model score.
- [x] Session/participant-aware collection and group split; unknown/no-hand scenarios.
- [x] Reproducible training, export, confusion matrix, per-class metrics, macro F1,
  unknown rejection, known false rejection, and no-hand detector false detections.
- [x] Inference time, update rate, and short-window stability surfaced and logged.
- [x] A 90-second trace tool checks output coverage without claiming ground truth.
- [x] Collect data for all 11 classes and unknown poses: 5 sessions (s01–s05),
  one participant (p01), both hands, varied setting/background/framing.
  Limitation: single participant.
- [x] Evaluate: s01 untouched test; threshold 0.55 chosen by rotating validation
  over s02–s05 (pooled 11-gesture macro F1 0.875); final test on s01 run once:
  accuracy 0.943, 11-gesture macro F1 0.965 (see README "Results").
- [x] Phone recognizer uses the all-five-session demo model at threshold 0.55; Java/Python parity 63,620 samples,
  0 different predictions; GPU inference about 40 ms/frame.
- [ ] Measure camera-to-result latency with synchronized device clocks or an optical event.
- [ ] Validate left/right hands, lighting, blur, occlusion, two hands, and interruptions.
- [ ] Confirm Part A phone playback remains smooth during laptop inference.
- [ ] Complete and retain a witnessed/recorded >=90-second hardware run.
- [ ] Commit/push to GitHub and create `BONUS-PartB` only after the above pass.

Current evidence (October 25, 2026): the Windows dependency environment is clean,
10/10 unit tests pass, the official detector asset loads, and one live 640x480 Part A
relay frame was decoded and processed without saving it. The detector reported one
hand. No trained custom classifier, accuracy result, 90-second Part B recognition
run, phone-browser dashboard check, or end-to-end latency result is claimed.

