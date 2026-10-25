package edu.purdue.cs536.smartglass.protocol;

import java.io.DataInputStream;
import java.io.DataOutputStream;
import java.io.EOFException;
import java.io.IOException;

/** Wire format shared by the glasses sender and phone receiver. */
public final class StreamProtocol {
    public static final int MAGIC = 0x43533536; // ASCII "CS56"
    public static final int VERSION = 2;
    public static final int MAX_JPEG_BYTES = 5 * 1024 * 1024;

    private StreamProtocol() {
    }

    public static void writePreamble(DataOutputStream output) throws IOException {
        output.writeInt(MAGIC);
        output.writeInt(VERSION);
        output.flush();
    }

    public static void readAndValidatePreamble(DataInputStream input) throws IOException {
        int magic = input.readInt();
        int version = input.readInt();
        if (magic != MAGIC) {
            throw new IOException("The peer is not a CS 536 smart-glass sender.");
        }
        if (version != VERSION) {
            throw new IOException("Unsupported stream protocol version: " + version);
        }
    }

    public static void writeFrame(
            DataOutputStream output,
            long sequence,
            long captureTimeMs,
            int width,
            int height,
            int rotationDegrees,
            int qualityTier,
            int jpegQuality,
            int targetFps,
            int previousSendTimeMs,
            byte[] jpeg
    ) throws IOException {
        if (jpeg.length <= 0 || jpeg.length > MAX_JPEG_BYTES) {
            throw new IOException("Invalid JPEG size: " + jpeg.length);
        }
        output.writeInt(jpeg.length);
        output.writeLong(sequence);
        output.writeLong(captureTimeMs);
        output.writeInt(width);
        output.writeInt(height);
        output.writeInt(rotationDegrees);
        output.writeInt(qualityTier);
        output.writeInt(jpegQuality);
        output.writeInt(targetFps);
        output.writeInt(previousSendTimeMs);
        output.write(jpeg);
        output.flush();
    }

    public static FrameHeader readFrameHeader(DataInputStream input) throws IOException {
        final int jpegLength;
        try {
            jpegLength = input.readInt();
        } catch (EOFException eof) {
            throw eof;
        }
        if (jpegLength <= 0 || jpegLength > MAX_JPEG_BYTES) {
            throw new IOException("Invalid JPEG size from sender: " + jpegLength);
        }
        return new FrameHeader(
                jpegLength,
                input.readLong(),
                input.readLong(),
                input.readInt(),
                input.readInt(),
                input.readInt(),
                input.readInt(),
                input.readInt(),
                input.readInt(),
                input.readInt()
        );
    }

    public static final class FrameHeader {
        public final int jpegLength;
        public final long sequence;
        public final long captureTimeMs;
        public final int width;
        public final int height;
        public final int rotationDegrees;
        public final int qualityTier;
        public final int jpegQuality;
        public final int targetFps;
        public final int previousSendTimeMs;

        public FrameHeader(
                int jpegLength,
                long sequence,
                long captureTimeMs,
                int width,
                int height,
                int rotationDegrees,
                int qualityTier,
                int jpegQuality,
                int targetFps,
                int previousSendTimeMs
        ) {
            this.jpegLength = jpegLength;
            this.sequence = sequence;
            this.captureTimeMs = captureTimeMs;
            this.width = width;
            this.height = height;
            this.rotationDegrees = rotationDegrees;
            this.qualityTier = qualityTier;
            this.jpegQuality = jpegQuality;
            this.targetFps = targetFps;
            this.previousSendTimeMs = previousSendTimeMs;
        }
    }
}

