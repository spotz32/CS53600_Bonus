# Paired augmentation study

Completed 5 seeds per experiment, 5 held-out-session folds per seed: 50 fits.
Original-only pooled macro F1 mean: 0.8143.
Augmented-training pooled macro F1 mean: 0.8340.
Mean paired difference: +0.0197.

Each validation fold contains original samples only. All derivatives of its
held-out session are excluded from training. p01/s01 is excluded throughout.
Per-fold/per-class metrics, confusion matrices, predictions and timing are saved
in each experiment directory. Paired tables compare identical seeds and sessions.

These are exploratory results: the fixed threshold 0.55 was selected previously
on these development sessions; p01/s01 was previously evaluated and used in the
deployed model. No new independent final test or unseen-person evaluation was
performed. Seeds repeat the same four held-out sessions; they measure
forest variability, not independent datasets. Do not interpret seed/fold
spread as an independent-sample confidence interval or choose the best seed.
Timing is host Python classifier timing, not Android end-to-end inference.
Original-only experiments precede augmented experiments, so timing may reflect
thermal/order effects. No deployed model was changed.
