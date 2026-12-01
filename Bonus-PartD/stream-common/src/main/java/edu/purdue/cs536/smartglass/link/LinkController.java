package edu.purdue.cs536.smartglass.link;

import java.util.Iterator;
import java.util.LinkedHashMap;
import java.util.Map;

/**
 * Receiver-feedback link controller used by the Part D glasses sender.
 *
 * <p>Part C showed three weaknesses of the Part A sender, which adapted on the time spent
 * in {@code socket.write()}: (1) writes return in ~1 ms until kernel buffers fill, so the
 * controller never saw congestion and stayed GOOD until the socket failed; (2) a dead peer
 * was only noticed after a TCP reset or a blocked write, often 5-15 s later or never; (3)
 * after every reconnect the stream restarted at POOR (320x240, 3 FPS) and needed ~11 s to
 * climb back to GOOD.
 *
 * <p>This controller instead uses per-record acknowledgements from the phone:
 * <ul>
 *   <li>an in-flight window caps unacknowledged frames, so stale frames are skipped at the
 *       source instead of queueing behind TCP head-of-line blocking;</li>
 *   <li>the oldest unacknowledged record bounds liveness detection to
 *       {@link #LIVENESS_TIMEOUT_MS};</li>
 *   <li>tier changes follow acknowledged round-trip time, window saturation and the glasses'
 *       encode time (so the 30 FPS tier backs off if the Air 2 CPU cannot keep up), with a
 *       short probe after reconnects because a Wi-Fi outage is not evidence of congestion;</li>
 *   <li>deadline-based pacing reaches the tier's target FPS despite 30 Hz camera jitter.</li>
 * </ul>
 *
 * <p>All times are monotonic milliseconds supplied by the caller, which keeps the class
 * deterministic and unit-testable. All methods are thread-safe.
 */
public final class LinkController {
    /**
     * Quality tiers, best first. Part C measured 9 ms (p95 13 ms) to encode a 640x480 frame on
     * the Air 2, 8 ms (p95 15 ms) to decode on the Pixel 5 and ~19 KB per frame, so neither
     * CPU (33 ms budget at 30 FPS) nor 5 GHz Wi-Fi (~4 Mbps) limits 30 FPS; Part A's 10 FPS
     * cap did. HIGH therefore targets the camera's 30 FPS, with a slightly lower JPEG quality.
     */
    public enum Tier {
        HIGH("HIGH", 60, 30, 1, 5, 120, Double.NaN),
        GOOD("GOOD", 65, 15, 1, 3, 200, 50),
        MODERATE("MODERATE", 50, 8, 1, 3, 350, 80),
        POOR("POOR", 35, 4, 2, 3, Double.POSITIVE_INFINITY, 150);

        public final String label;
        public final int jpegQuality;
        public final int targetFps;
        public final int scaleDivisor;
        /** Unacknowledged frames allowed; HIGH allows ~165 ms of video in flight. */
        public final int windowFrames;
        /** Step down when the smoothed RTT exceeds this value. */
        final double downRttMs;
        /** Step up (to the next better tier) only while the smoothed RTT stays below this. */
        final double upRttMs;

        Tier(String label, int jpegQuality, int targetFps, int scaleDivisor, int windowFrames,
             double downRttMs, double upRttMs) {
            this.label = label;
            this.jpegQuality = jpegQuality;
            this.targetFps = targetFps;
            this.scaleDivisor = scaleDivisor;
            this.windowFrames = windowFrames;
            this.downRttMs = downRttMs;
            this.upRttMs = upRttMs;
        }

        public int frameIntervalMs() {
            return 1000 / targetFps;
        }

        public int protocolValue() {
            return ordinal();
        }

        public static String labelOf(int protocolValue) {
            Tier[] tiers = values();
            return protocolValue >= 0 && protocolValue < tiers.length
                    ? tiers[protocolValue].label : "UNKNOWN(" + protocolValue + ")";
        }

        Tier better() {
            return this == HIGH ? HIGH : values()[ordinal() - 1];
        }

        Tier worse() {
            return this == POOR ? POOR : values()[ordinal() + 1];
        }
    }

    public enum Decision {
        /** Encode and send this camera frame. */
        SEND,
        /** Too early for the tier's frame rate. */
        PACING_WAIT,
        /** Too many frames are unacknowledged; skip to avoid building queueing delay. */
        WINDOW_FULL,
        /** No live connection. */
        NOT_CONNECTED
    }

    public static final long LIVENESS_TIMEOUT_MS = 2_500;
    public static final long HEARTBEAT_IDLE_MS = 500;
    /** Accept a camera frame this early so 33 ms camera jitter does not cost a whole period. */
    public static final long PACING_SLACK_MS = 12;
    static final long MIN_TIER_DWELL_MS = 1_000;
    static final long UPGRADE_HOLD_MS = 3_000;
    static final long PROBE_UPGRADE_HOLD_MS = 1_000;
    static final long PROBE_WINDOW_MS = 5_000;
    static final long WINDOW_FULL_MEMORY_MS = 1_000;
    static final double RTT_ALPHA = 0.25;
    static final double ENCODE_ALPHA = 0.2;
    /** Step down when encoding uses more than this share of the frame interval. */
    static final double ENCODE_DOWN_SHARE = 0.8;
    /** Step up only if encoding would use less than this share of the better tier's interval. */
    static final double ENCODE_UP_SHARE = 0.6;

    private static final class Pending {
        final long sentMs;
        final long sentWallMs;
        final boolean frame;

        Pending(long sentMs, long sentWallMs, boolean frame) {
            this.sentMs = sentMs;
            this.sentWallMs = sentWallMs;
            this.frame = frame;
        }
    }

    private final Map<Long, Pending> inFlight = new LinkedHashMap<>();
    private Tier tier = Tier.HIGH;
    /**
     * Tier in effect when the last ACK arrived, i.e. the last tier the link was proven to carry.
     * When the peer vanishes the window fills and {@link #evaluate} steps down once per second
     * until liveness expires (HIGH to POOR in 2.5 s), but that is a dead link, not congestion.
     */
    private Tier tierAtLastAck = Tier.HIGH;
    private double encodeEwmaMs = Double.NaN;
    private boolean connected;
    private int framesInFlight;
    private long tierChangedMs = Long.MIN_VALUE / 2;
    private long healthySinceMs = -1;
    private long probeUntilMs = Long.MIN_VALUE;
    private long lastWindowFullMs = Long.MIN_VALUE / 2;
    private long lastSendMs;
    private long nextFrameDueMs;
    private double rttEwmaMs = Double.NaN;
    private double windowRttMinMs = Double.NaN;
    private long windowClockOffsetMs;
    private double windowClockUncertaintyMs = Double.NaN;
    private long windowSkips;
    private long totalWindowSkips;
    private long acks;

    /** Fresh streaming session: start at HIGH with no history; congestion steps down in ~1 s. */
    public synchronized void reset() {
        inFlight.clear();
        framesInFlight = 0;
        tier = Tier.HIGH;
        tierAtLastAck = Tier.HIGH;
        encodeEwmaMs = Double.NaN;
        connected = false;
        tierChangedMs = Long.MIN_VALUE / 2;
        healthySinceMs = -1;
        probeUntilMs = Long.MIN_VALUE;
        lastWindowFullMs = Long.MIN_VALUE / 2;
        nextFrameDueMs = 0;
        rttEwmaMs = Double.NaN;
        totalWindowSkips = 0;
        acks = 0;
        resetWindowStats();
    }

    /**
     * A connection was (re-)established. After an outage the stream resumes at GOOD (or the
     * lower tier it held when the link last acknowledged data) and probes upward quickly: link
     * loss is not congestion, and Part A's restart at POOR cost ~11 s of degraded video after
     * every Wi-Fi blip. Step-downs taken while no ACKs arrived are discarded; the first Part D
     * field runs resumed at POOR after every phone outage and needed ~3.3 s to reach HIGH.
     */
    public synchronized void onConnected(long nowMs, boolean afterFailure) {
        inFlight.clear();
        framesInFlight = 0;
        connected = true;
        lastSendMs = nowMs;
        nextFrameDueMs = 0;
        rttEwmaMs = Double.NaN;
        healthySinceMs = -1;
        lastWindowFullMs = Long.MIN_VALUE / 2;
        if (afterFailure) {
            if (tierAtLastAck.ordinal() < tier.ordinal()) {
                tier = tierAtLastAck;
            }
            if (tier == Tier.HIGH) {
                tier = Tier.GOOD;
            }
            probeUntilMs = nowMs + PROBE_WINDOW_MS;
            tierChangedMs = nowMs - MIN_TIER_DWELL_MS; // allow an immediate probe upgrade
        }
    }

    public synchronized void onDisconnected() {
        connected = false;
        inFlight.clear();
        framesInFlight = 0;
    }

    public synchronized Decision shouldSendFrame(long nowMs) {
        if (!connected) {
            return Decision.NOT_CONNECTED;
        }
        if (nextFrameDueMs != 0 && nowMs + PACING_SLACK_MS < nextFrameDueMs) {
            return Decision.PACING_WAIT;
        }
        if (framesInFlight >= tier.windowFrames) {
            lastWindowFullMs = nowMs;
            windowSkips++;
            totalWindowSkips++;
            return Decision.WINDOW_FULL;
        }
        long interval = tier.frameIntervalMs();
        nextFrameDueMs = nextFrameDueMs == 0 || nowMs - nextFrameDueMs > interval
                ? nowMs + interval
                : nextFrameDueMs + interval;
        return Decision.SEND;
    }

    public synchronized void onFrameSent(long sequence, long nowMs, long wallMs) {
        if (inFlight.put(sequence, new Pending(nowMs, wallMs, true)) == null) {
            framesInFlight++;
        }
        lastSendMs = nowMs;
    }

    /** Records how long the glasses took to JPEG-encode one frame. */
    public synchronized void onEncodeTime(long encodeMs) {
        encodeEwmaMs = Double.isNaN(encodeEwmaMs)
                ? encodeMs : encodeEwmaMs * (1 - ENCODE_ALPHA) + encodeMs * ENCODE_ALPHA;
    }

    public synchronized void onHeartbeatSent(long heartbeatId, long nowMs, long wallMs) {
        inFlight.put(heartbeatId, new Pending(nowMs, wallMs, false));
        lastSendMs = nowMs;
    }

    public synchronized boolean heartbeatDue(long nowMs) {
        return connected && nowMs - lastSendMs >= HEARTBEAT_IDLE_MS;
    }

    /**
     * Records an acknowledgement and returns its RTT, or -1 for an unknown ID. Records sent
     * before the acknowledged one are also cleared: TCP is ordered, so the phone has read them.
     */
    public synchronized long onAck(long id, long receiverWallMs, long nowMs) {
        Pending pending = inFlight.get(id);
        if (pending == null) {
            return -1;
        }
        Iterator<Map.Entry<Long, Pending>> iterator = inFlight.entrySet().iterator();
        while (iterator.hasNext()) {
            Map.Entry<Long, Pending> entry = iterator.next();
            if (entry.getValue().frame) {
                framesInFlight--;
            }
            iterator.remove();
            if (entry.getKey() == id) {
                break;
            }
        }
        tierAtLastAck = tier;
        long rtt = Math.max(0, nowMs - pending.sentMs);
        rttEwmaMs = Double.isNaN(rttEwmaMs) ? rtt : rttEwmaMs * (1 - RTT_ALPHA) + rtt * RTT_ALPHA;
        acks++;
        if (Double.isNaN(windowRttMinMs) || rtt < windowRttMinMs) {
            // NTP-style estimate from the fastest exchange in the reporting window.
            windowRttMinMs = rtt;
            windowClockOffsetMs = receiverWallMs - (pending.sentWallMs + rtt / 2);
            windowClockUncertaintyMs = rtt / 2.0;
        }
        return rtt;
    }

    /** True when the oldest unacknowledged record has waited longer than the timeout. */
    public synchronized boolean livenessExpired(long nowMs) {
        if (!connected || inFlight.isEmpty()) {
            return false;
        }
        Pending oldest = inFlight.values().iterator().next();
        return nowMs - oldest.sentMs > LIVENESS_TIMEOUT_MS;
    }

    public synchronized long oldestUnackedAgeMs(long nowMs) {
        if (inFlight.isEmpty()) {
            return 0;
        }
        return nowMs - inFlight.values().iterator().next().sentMs;
    }

    /** Re-evaluates the tier; call at least once per frame or heartbeat interval. */
    public synchronized Tier evaluate(long nowMs) {
        if (!connected) {
            return tier;
        }
        boolean windowRecentlyFull = nowMs - lastWindowFullMs < WINDOW_FULL_MEMORY_MS;
        boolean haveRtt = !Double.isNaN(rttEwmaMs);
        boolean cpuBound = !Double.isNaN(encodeEwmaMs)
                && encodeEwmaMs > ENCODE_DOWN_SHARE * tier.frameIntervalMs();
        boolean congested = cpuBound || windowRecentlyFull
                || (haveRtt && rttEwmaMs > tier.downRttMs);
        boolean cpuRoom = Double.isNaN(encodeEwmaMs)
                || encodeEwmaMs < ENCODE_UP_SHARE * tier.better().frameIntervalMs();
        boolean healthy = !windowRecentlyFull && haveRtt && cpuRoom
                && tier != Tier.HIGH && rttEwmaMs < tier.upRttMs;
        if (healthy) {
            if (healthySinceMs < 0) {
                healthySinceMs = nowMs;
            }
        } else {
            healthySinceMs = -1;
        }
        if (nowMs - tierChangedMs < MIN_TIER_DWELL_MS) {
            return tier;
        }
        if (congested && tier != Tier.POOR) {
            changeTo(tier.worse(), nowMs);
            probeUntilMs = Long.MIN_VALUE; // a real congestion signal ends the fast probe
        } else if (healthy) {
            long hold = nowMs < probeUntilMs ? PROBE_UPGRADE_HOLD_MS : UPGRADE_HOLD_MS;
            if (nowMs - healthySinceMs >= hold) {
                changeTo(tier.better(), nowMs);
            }
        }
        return tier;
    }

    private void changeTo(Tier next, long nowMs) {
        if (next == tier) {
            return;
        }
        tier = next;
        tierChangedMs = nowMs;
        healthySinceMs = -1;
        nextFrameDueMs = 0;
    }

    public synchronized Tier tier() {
        return tier;
    }

    public synchronized boolean isConnected() {
        return connected;
    }

    public synchronized int framesInFlight() {
        return framesInFlight;
    }

    public synchronized double encodeEwmaMs() {
        return encodeEwmaMs;
    }

    public synchronized double rttEwmaMs() {
        return rttEwmaMs;
    }

    public synchronized long totalWindowSkips() {
        return totalWindowSkips;
    }

    public synchronized long acks() {
        return acks;
    }

    /** Snapshot for periodic LINK_STATS logging; resets the per-window statistics. */
    public synchronized Stats drainStats(long nowMs) {
        Stats stats = new Stats(tier, rttEwmaMs, windowRttMinMs, framesInFlight,
                oldestUnackedAgeMs(nowMs), windowSkips, acks,
                windowClockOffsetMs, windowClockUncertaintyMs);
        resetWindowStats();
        return stats;
    }

    private void resetWindowStats() {
        windowRttMinMs = Double.NaN;
        windowClockOffsetMs = 0;
        windowClockUncertaintyMs = Double.NaN;
        windowSkips = 0;
    }

    public static final class Stats {
        public final Tier tier;
        public final double rttEwmaMs;
        public final double rttMinMs;
        public final int framesInFlight;
        public final long oldestUnackedAgeMs;
        public final long windowSkips;
        public final long totalAcks;
        /** Phone wall clock minus glasses wall clock; valid only when uncertainty is a number. */
        public final long clockOffsetMs;
        public final double clockUncertaintyMs;

        Stats(Tier tier, double rttEwmaMs, double rttMinMs, int framesInFlight,
              long oldestUnackedAgeMs, long windowSkips, long totalAcks,
              long clockOffsetMs, double clockUncertaintyMs) {
            this.tier = tier;
            this.rttEwmaMs = rttEwmaMs;
            this.rttMinMs = rttMinMs;
            this.framesInFlight = framesInFlight;
            this.oldestUnackedAgeMs = oldestUnackedAgeMs;
            this.windowSkips = windowSkips;
            this.totalAcks = totalAcks;
            this.clockOffsetMs = clockOffsetMs;
            this.clockUncertaintyMs = clockUncertaintyMs;
        }
    }
}
