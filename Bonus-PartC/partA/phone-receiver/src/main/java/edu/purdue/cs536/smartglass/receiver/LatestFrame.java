package edu.purdue.cs536.smartglass.receiver;

/** Immutable JPEG frame retained for phone display and laptop relay. */
final class LatestFrame {
    final byte[] jpeg;
    final long sequence;
    final long captureTimeMs;
    final long receiveTimeMs;
    final int width;
    final int height;
    final int qualityTier;
    final int jpegQuality;
    final int targetFps;
    final int senderSendTimeMs;

    LatestFrame(
            byte[] jpeg,
            long sequence,
            long captureTimeMs,
            long receiveTimeMs,
            int width,
            int height,
            int qualityTier,
            int jpegQuality,
            int targetFps,
            int senderSendTimeMs
    ) {
        this.jpeg = jpeg;
        this.sequence = sequence;
        this.captureTimeMs = captureTimeMs;
        this.receiveTimeMs = receiveTimeMs;
        this.width = width;
        this.height = height;
        this.qualityTier = qualityTier;
        this.jpegQuality = jpegQuality;
        this.targetFps = targetFps;
        this.senderSendTimeMs = senderSendTimeMs;
    }
}

