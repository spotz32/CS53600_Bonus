package edu.purdue.cs536.smartglass.receiver;

import android.content.Context;
import android.graphics.Bitmap;
import android.graphics.BitmapFactory;
import android.os.SystemClock;
import android.util.Log;

import com.google.mediapipe.framework.image.BitmapImageBuilder;
import com.google.mediapipe.framework.image.MPImage;
import com.google.mediapipe.tasks.core.BaseOptions;
import com.google.mediapipe.tasks.core.Delegate;
import com.google.mediapipe.tasks.vision.core.RunningMode;
import com.google.mediapipe.tasks.vision.handlandmarker.HandLandmarker;
import com.google.mediapipe.tasks.vision.handlandmarker.HandLandmarkerResult;
import edu.purdue.cs536.smartglass.protocol.GestureForest;

import java.util.ArrayDeque;
import java.util.LinkedHashMap;
import java.util.Locale;
import java.util.Map;
import java.util.concurrent.Executors;
import java.util.concurrent.ScheduledExecutorService;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicReference;

/** All model work runs on one worker, including GPU initialization and teardown. */
final class PhoneGestureRecognizer implements AutoCloseable {
    private static final String TAG = "CS536Recognition";
    /** Model-score rejection threshold, chosen by rotating validation over sessions s02-s05 (Part B). */
    private static final double REJECT_THRESHOLD = 0.55;
    private final Context context;
    private final RecognitionControl control;
    private final ScheduledExecutorService worker = Executors.newSingleThreadScheduledExecutor();
    private final AtomicReference<LatestFrame> latest = new AtomicReference<>();
    private final ArrayDeque<Vote> votes = new ArrayDeque<>();
    private HandLandmarker detector;
    private GestureForest forest;
    private String backend = "initializing";
    private boolean failed;
    private volatile boolean closed;
    private volatile long receivedAt;
    private long observedRevision = -1;

    private static final class Vote {
        final long at;
        final String label;
        final double score;
        Vote(long at, String label, double score) { this.at = at; this.label = label; this.score = score; }
    }

    PhoneGestureRecognizer(Context context, RecognitionControl control) {
        this.context = context.getApplicationContext();
        this.control = control;
        worker.scheduleWithFixedDelay(this::tick, 0, 167, TimeUnit.MILLISECONDS);
    }

    void offer(LatestFrame frame) {
        receivedAt = SystemClock.elapsedRealtime();
        if (!closed && control.isEnabled()) { latest.set(frame); }
    }

    private HandLandmarker createDetector(Delegate delegate) {
        BaseOptions base = BaseOptions.builder().setModelAssetPath("hand_landmarker.task")
                .setDelegate(delegate).build();
        return HandLandmarker.createFromOptions(context, HandLandmarker.HandLandmarkerOptions.builder()
                .setBaseOptions(base).setRunningMode(RunningMode.IMAGE).setNumHands(2)
                .setMinHandDetectionConfidence(0.5f).setMinHandPresenceConfidence(0.5f)
                .setMinTrackingConfidence(0.5f).build());
    }

    private void initialize() throws Exception {
        if (forest == null) { forest = new GestureForest(context.getAssets().open("gesture_forest.bin")); }
        if (detector == null) {
            try {
                detector = createDetector(Delegate.GPU);
                backend = "GPU";
            } catch (RuntimeException | LinkageError error) {
                Log.w(TAG, "GPU unavailable; using CPU", error);
                detector = createDetector(Delegate.CPU);
                backend = "CPU";
            }
            Log.i(TAG, "Phone hand detector ready: " + backend + "; classifier classes=" + forest.labels.length);
        }
    }

    private void tick() {
        if (closed) { return; }
        long revision = control.revision();
        if (revision != observedRevision) {
            votes.clear();
            latest.set(null); // Never classify a buffered frame from before a toggle.
            failed = false;
            observedRevision = revision;
        }
        if (!control.isEnabled() || failed) { latest.set(null); return; }
        LatestFrame frame = latest.getAndSet(null);
        if (frame == null) {
            if (SystemClock.elapsedRealtime() - receivedAt > 1500) {
                votes.clear();
                publish(revision, "disconnected", "Waiting for glasses video", "unknown", 0, 0, false);
            }
            return;
        }
        Bitmap bitmap = null;
        MPImage image = null;
        try {
            initialize();
            // Initialization can take seconds; wait for a fresh frame rather than classifying an old pose.
            if (System.currentTimeMillis() - frame.receiveTimeMs > 1500) { return; }
            long start = SystemClock.elapsedRealtime();
            BitmapFactory.Options options = new BitmapFactory.Options();
            options.inPreferredConfig = Bitmap.Config.ARGB_8888;
            bitmap = BitmapFactory.decodeByteArray(frame.jpeg, 0, frame.jpeg.length, options);
            if (bitmap == null) { return; }
            image = new BitmapImageBuilder(bitmap).build();
            HandLandmarkerResult result;
            try {
                result = detector.detect(image);
            } catch (RuntimeException error) {
                if (!"GPU".equals(backend)) { throw error; }
                Log.w(TAG, "GPU inference failed; switching to CPU", error);
                detector.close();
                detector = null;
                detector = createDetector(Delegate.CPU);
                backend = "CPU";
                result = detector.detect(image);
            }
            String state, label, gesture;
            double score = 0;
            int hands = result.landmarks().size();
            if (hands == 0) {
                votes.clear(); state = "no_hand"; label = "No hand detected"; gesture = "no_hand";
            } else if (hands > 1) {
                votes.clear(); state = "multiple_hands"; label = "Show one hand"; gesture = "multiple_hands";
            } else {
                float[][] points = new float[21][3];
                for (int i = 0; i < 21; i++) {
                    points[i][0] = result.landmarks().get(0).get(i).x();
                    points[i][1] = result.landmarks().get(0).get(i).y();
                    points[i][2] = result.landmarks().get(0).get(i).z();
                }
                String handedness = result.handedness().get(0).get(0).categoryName();
                double[] scores = forest.predict(GestureForest.features(points, handedness));
                int best = 0;
                for (int i = 1; i < scores.length; i++) { if (scores[i] > scores[best]) { best = i; } }
                String candidate = scores[best] < REJECT_THRESHOLD ? "unknown" : forest.labels[best];
                Vote smoothed = smooth(candidate, scores[best]);
                gesture = smoothed.label; score = smoothed.score;
                state = "unknown".equals(gesture) ? "unknown_gesture" : "recognized";
                label = displayName(gesture);
            }
            double elapsed = SystemClock.elapsedRealtime() - start;
            publish(revision, state, label, gesture, score, elapsed, true);
            Log.i(TAG, "PREDICTION frame=" + frame.sequence + ";gesture=" + gesture
                    + ";score=" + score + ";inference_ms=" + elapsed + ";delegate=" + backend);
        } catch (Exception | LinkageError error) {
            failed = true;
            votes.clear();
            publish(revision, "model_error", "Recognition error - toggle off/on to retry", "unknown", 0, 0, false);
            Log.e(TAG, "Phone recognition failed", error);
        } finally {
            if (image != null) { image.close(); }
            if (bitmap != null && !bitmap.isRecycled()) { bitmap.recycle(); }
        }
    }

    private Vote smooth(String label, double score) {
        long now = SystemClock.elapsedRealtime();
        votes.addLast(new Vote(now, label, score));
        while (!votes.isEmpty() && votes.peekFirst().at < now - 500) { votes.removeFirst(); }
        Map<String, double[]> totals = new LinkedHashMap<>();
        for (Vote vote : votes) {
            double[] total = totals.get(vote.label);
            if (total == null) { total = new double[2]; totals.put(vote.label, total); }
            total[0]++; total[1] += vote.score;
        }
        String winner = label;
        double bestCount = -1, bestTotal = -1;
        for (Map.Entry<String, double[]> item : totals.entrySet()) {
            double[] total = item.getValue();
            if (total[0] > bestCount || (total[0] == bestCount && total[1] > bestTotal)) {
                winner = item.getKey(); bestCount = total[0]; bestTotal = total[1];
            }
        }
        return new Vote(now, winner, bestTotal / bestCount);
    }

    private void publish(long revision, String state, String label, String gesture, double score,
                         double elapsed, boolean inferred) {
        control.result(revision, state, label, gesture, score, elapsed, backend,
                forest != null && forest.demoOnly, inferred);
    }

    private static String displayName(String label) {
        if ("open_palm".equals(label)) { return "Stop"; }
        if ("unknown".equals(label)) { return "Unknown gesture"; }
        if ("ok_sign".equals(label)) { return "OK sign"; }
        String text = label.replace('_', ' ');
        return text.substring(0, 1).toUpperCase(Locale.ROOT) + text.substring(1);
    }

    @Override public void close() {
        closed = true;
        latest.set(null);
        worker.execute(() -> { if (detector != null) { detector.close(); detector = null; } });
        worker.shutdown();
    }
}
