package edu.purdue.cs536.smartglass.receiver;

import org.json.JSONException;
import org.json.JSONObject;
import org.json.JSONArray;
import java.util.ArrayDeque;
import java.util.UUID;

/** Shared phone UI / relay control state for recognition running on this phone. */
final class RecognitionControl {
    private boolean enabled;
    private long revision;
    private String label = "Starting phone recognition";
    private String state = "unavailable";
    private long lastResultMs;
    private double score;
    private double inferenceMs;
    private String delegate = "initializing";
    private boolean demoOnly;
    private long inferences;
    private String gestureLabel = "unknown";
    private final String sessionId = UUID.randomUUID().toString();
    private final ArrayDeque<JSONObject> events = new ArrayDeque<>();

    synchronized void setEnabled(boolean value) {
        if (enabled != value) {
            enabled = value;
            revision++;
            lastResultMs = 0;
        }
    }

    synchronized void toggle() { setEnabled(!enabled); }
    synchronized boolean isEnabled() { return enabled; }
    synchronized long revision() { return revision; }

    synchronized void result(long resultRevision, String resultState, String resultLabel,
                             String gesture, double resultScore, double elapsedMs,
                             String backend, boolean demo, boolean inferred) {
        if (resultRevision != revision || !enabled) { return; }
        state = resultState;
        label = resultLabel;
        lastResultMs = android.os.SystemClock.elapsedRealtime();
        gestureLabel = gesture;
        score = resultScore;
        inferenceMs = elapsedMs;
        delegate = backend;
        demoOnly = demo;
        if (inferred) {
            inferences++;
            try {
                events.addLast(new JSONObject().put("prediction_sequence", inferences)
                        .put("recognition_time_unix_ms", System.currentTimeMillis())
                        .put("state", state).put("gesture_label", gestureLabel)
                        .put("score", score).put("inference_ms", inferenceMs));
                while (events.size() > 20000) { events.removeFirst(); }
            } catch (JSONException error) { throw new IllegalStateException(error); }
        }
    }

    synchronized String displayText() {
        if (!enabled) { return "Gesture recognition off"; }
        if (lastResultMs == 0 || android.os.SystemClock.elapsedRealtime() - lastResultMs > 5000) {
            return "Recognition on - waiting for fresh video";
        }
        return "Gesture: " + label;
    }

    synchronized String json() {
        return json(null);
    }

    synchronized String json(String query) {
        try {
            JSONObject status = new JSONObject().put("enabled", enabled).put("revision", revision)
                    .put("runtime", "phone")
                    .put("state", enabled ? state : "paused")
                    .put("label", enabled ? label : "Recognition off")
                    .put("gesture_label", enabled ? gestureLabel : JSONObject.NULL)
                    .put("score", enabled ? score : JSONObject.NULL)
                    .put("inference_ms", inferenceMs).put("delegate", delegate)
                    .put("demo_only", demoOnly).put("inferences", inferences);
            if (query != null && query.contains("after_prediction=")) {
                long after = 0;
                String requestedSession = null;
                for (String item : query.split("&")) {
                    String[] pair = item.split("=", 2);
                    if (pair.length != 2) { continue; }
                    if ("after_prediction".equals(pair[0])) {
                        try { after = Long.parseLong(pair[1]); } catch (NumberFormatException ignored) { }
                    }
                    if ("recognition_session_id".equals(pair[0])) { requestedSession = pair[1]; }
                }
                if (!sessionId.equals(requestedSession)) { after = 0; }
                JSONArray selected = new JSONArray();
                for (JSONObject event : events) {
                    if (event.getLong("prediction_sequence") > after) { selected.put(event); }
                }
                status.put("prediction_buffer", new JSONObject().put("recognition_session_id", sessionId)
                        .put("first_available_sequence", events.isEmpty() ? JSONObject.NULL : events.peekFirst().getLong("prediction_sequence"))
                        .put("latest_sequence", inferences).put("events", selected));
            }
            return status.toString();
        } catch (JSONException error) { throw new IllegalStateException(error); }
    }
}
