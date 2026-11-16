# Data layout

The collector writes append-only manifests beneath:

```text
data/raw/PARTICIPANT/SESSION/LABEL/samples.jsonl
```

Raw data is ignored by Git because it can contain identifiable imagery. Consent,
course policy, storage, and deletion obligations remain the researcher's
responsibility. Share only data that participants agreed may be shared.

Every adjacent frame from one recording retains the same participant/session
group. Training splits whole groups, never neighboring frames.

## Generated sessions

Every real session can be augmented: `augment_sessions.py --source sNN` (both
`--mode exposure` and `--mode rotations`) writes to `data/raw/p01/sNN-augmentations/`
with session IDs like `sNN-aug-mirror` and source group `p01/sNN`. s01–s05 are all
augmented this way. The s01 description below applies to each.

`scripts/augment_sessions.py --participant p01` creates synthetic derivatives of
`p01/s01` under `data/raw/p01/s01-augmentations/`: `mirror/` horizontally mirrors each image and its landmarks (Left/Right
handedness is swapped); `exposure/` contains 0.65x darker and 1.35x brighter images with
hand detection rerun on the saved images. These folders are generated variations,
not new recording sessions; only folders directly under `p01/` such as `s01`,
`s02`, ... are real recordings. Rows use session IDs like `s01-aug-mirror`. Existing destination folders are never overwritten.

Each generated row retains its original capture timestamp and records
`synthetic`, `source_group`, `source_image`, `source_sample_id`, and augmentation
parameters. `augmentation.json` records generation status and counts. Training
and evaluation use `source_group` so originals and derivatives stay together.
These folders therefore do not satisfy the independent recording-group minimum.
Mirroring uses the source detection geometry; brightness variants measure how the
detector responds to modified pixels. Neither transformation invents new poses.

Do not append new camera recordings into these generated `s01-augmentations` folders. Use
a new session ID for a genuinely separate recording. Retraining is a separate step;
generating these images does not replace the classifier already installed on the phone.

`augment_sessions.py --participant p01 --mode rotations` creates two more
derivative folders: `rotate-minus5/` has -5 degree rotations, and `rotate-plus5/` has +5 degree
rotations. Each contains both original and horizontally mirrored source images.
The canvas expands with dark padding to avoid cropping the hand. Hand detection
is rerun on every saved image, including mirrored variants, rather than reusing
unrotated coordinates. Rotation parameters and mirrored status are recorded in
each manifest row. Both folders retain source group `p01/s01`.

