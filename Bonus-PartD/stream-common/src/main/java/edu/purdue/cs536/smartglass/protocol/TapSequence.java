package edu.purdue.cs536.smartglass.protocol;

/** Recognizes three taps, including firmware that reports a double tap as one event. */
public final class TapSequence {
    public static final long MAX_GAP_MS = 650;
    private long previousMs;
    private int count;

    public boolean add(long nowMs, int taps) {
        if (count == 0 || nowMs - previousMs > MAX_GAP_MS) { count = 0; }
        previousMs = nowMs;
        count += taps;
        if (count >= 3) {
            count = 0;
            return true;
        }
        return false;
    }
}
