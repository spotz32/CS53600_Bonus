package edu.purdue.cs536.smartglass.sender;

/** Selects a low-latency JPEG quality tier from recent encode and socket-write time. */
final class AdaptiveQualityController {
    enum Tier {
        GOOD("GOOD", 70, 10, 1),
        MODERATE("MODERATE", 50, 6, 1),
        POOR("POOR", 35, 3, 2);

        final String label;
        final int jpegQuality;
        final int targetFps;
        final int scaleDivisor;

        Tier(String label, int jpegQuality, int targetFps, int scaleDivisor) {
            this.label = label;
            this.jpegQuality = jpegQuality;
            this.targetFps = targetFps;
            this.scaleDivisor = scaleDivisor;
        }

        int frameIntervalMs() {
            return 1000 / targetFps;
        }

        int protocolValue() {
            return ordinal();
        }
    }

    private Tier tier = Tier.GOOD;
    private double averageSendMs;
    private double averageTotalMs;
    private int healthySamples;
    private long lastChangeMs;

    synchronized Tier tier() {
        return tier;
    }

    synchronized double averageSendMs() {
        return averageSendMs;
    }

    synchronized Tier recordFrame(long sendMs, long totalMs, long nowMs) {
        if (averageTotalMs == 0) {
            averageSendMs = sendMs;
            averageTotalMs = totalMs;
        } else {
            averageSendMs = averageSendMs * 0.8 + sendMs * 0.2;
            averageTotalMs = averageTotalMs * 0.8 + totalMs * 0.2;
        }

        boolean healthy;
        switch (tier) {
            case GOOD:
                healthy = averageSendMs < 35 && averageTotalMs < 90;
                break;
            case MODERATE:
                healthy = averageSendMs < 45 && averageTotalMs < 130;
                break;
            default:
                healthy = averageSendMs < 80 && averageTotalMs < 220;
                break;
        }
        healthySamples = healthy ? healthySamples + 1 : 0;

        if (nowMs - lastChangeMs < 2_000) {
            return tier;
        }
        if (tier == Tier.GOOD && (averageSendMs > 75 || averageTotalMs > 150)) {
            changeTo(Tier.MODERATE, nowMs);
        } else if (tier == Tier.MODERATE
                && (averageSendMs > 170 || averageTotalMs > 300)) {
            changeTo(Tier.POOR, nowMs);
        } else if (tier == Tier.MODERATE && healthySamples >= 30) {
            changeTo(Tier.GOOD, nowMs);
        } else if (tier == Tier.POOR && healthySamples >= 18) {
            changeTo(Tier.MODERATE, nowMs);
        }
        return tier;
    }

    synchronized Tier recordNetworkFailure(long nowMs) {
        changeTo(Tier.POOR, nowMs);
        return tier;
    }

    synchronized void reset() {
        tier = Tier.GOOD;
        averageSendMs = 0;
        averageTotalMs = 0;
        healthySamples = 0;
        lastChangeMs = 0;
    }

    private void changeTo(Tier next, long nowMs) {
        if (tier == next) {
            return;
        }
        tier = next;
        healthySamples = 0;
        lastChangeMs = nowMs;
    }
}
