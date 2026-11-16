# Model assets

`hand_landmarker.task` is downloaded by `scripts/Setup-PartB.ps1` from Google's
official MediaPipe model bucket. Record the printed SHA-256 in the experiment
notes because upstream model assets may be replaced.

The checked-in float16 v1 asset is 7,819,105 bytes with SHA-256
`fbc2a30080c3c557093b5ddfc334698132eb341044ccee322ccf8bcf3607cde1`.

`gesture_classifier.joblib` is intentionally not checked in: it must be created
from real, session-grouped recordings by `scripts/train.py`. The artifact embeds
its feature schema, class list, creation time, class counts, random seed, source
manifests, held-out groups, and the fact that scores are not calibrated.

Do not rename a placeholder or an untrained estimator to this filename.

