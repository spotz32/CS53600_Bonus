package edu.purdue.cs536.smartglass.protocol;

import java.io.DataInputStream;
import java.io.DataOutputStream;
import java.io.IOException;

/**
 * Wire format shared by the glasses sender and phone receiver.
 *
 * <p>Version 3 (Part D) keeps the Part A frame header but frames every record with a
 * type so that the sender can emit heartbeats while idle, and adds a reverse channel on
 * the same TCP connection: the phone acknowledges every frame and heartbeat. The
 * acknowledgements give the glasses end-to-end liveness, round-trip time and an in-flight
 * window, none of which the Part A socket-write timer could observe.
 */
public final class StreamProtocol {
    public static final int MAGIC = 0x43533536; // ASCII "CS56"
    public static final int VERSION = 3;
    public static final int MAX_JPEG_BYTES = 5 * 1024 * 1024;

    /** Sender to phone: JPEG frame (Part A header follows). */
    public static final int RECORD_FRAME = 1;
    /** Sender to phone: liveness probe sent when no frame was written recently. */
    public static final int RECORD_HEARTBEAT = 2;
    /** Phone to sender: acknowledgement of one frame or heartbeat. */
    public static final int RECORD_ACK = 3;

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
            throw new IOException("Unsupported stream protocol version " + version
                    + " (this build speaks " + VERSION + "; install the matching Part D sender)");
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
        output.writeInt(RECORD_FRAME);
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

    /** Heartbeat IDs are negative so they never collide with frame sequence numbers. */
    public static void writeHeartbeat(DataOutputStream output, long heartbeatId, long senderWallMs)
            throws IOException {
        if (heartbeatId >= 0) {
            throw new IllegalArgumentException("Heartbeat IDs must be negative");
        }
        output.writeInt(RECORD_HEARTBEAT);
        output.writeLong(heartbeatId);
        output.writeLong(senderWallMs);
        output.flush();
    }

    public static void writeAck(DataOutputStream output, long id, long receiverWallMs)
            throws IOException {
        output.writeInt(RECORD_ACK);
        output.writeLong(id);
        output.writeLong(receiverWallMs);
        output.flush();
    }

    /** Reads the next sender record type; EOFException signals a clean close. */
    public static int readRecordType(DataInputStream input) throws IOException {
        int type = input.readInt();
        if (type != RECORD_FRAME && type != RECORD_HEARTBEAT) {
            throw new IOException("Unexpected record type from sender: " + type);
        }
        return type;
    }

    /** Reads the body of a heartbeat record (after its type) and returns its ID. */
    public static Heartbeat readHeartbeatBody(DataInputStream input) throws IOException {
        long id = input.readLong();
        long senderWallMs = input.readLong();
        if (id >= 0) {
            throw new IOException("Invalid heartbeat ID from sender: " + id);
        }
        return new Heartbeat(id, senderWallMs);
    }

    /** Reads the body of a frame record (after its type), excluding the JPEG bytes. */
    public static FrameHeader readFrameHeader(DataInputStream input) throws IOException {
        int jpegLength = input.readInt();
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

    /** Reads one acknowledgement sent by the phone. */
    public static Ack readAck(DataInputStream input) throws IOException {
        int type = input.readInt();
        if (type != RECORD_ACK) {
            throw new IOException("Unexpected record type from receiver: " + type);
        }
        return new Ack(input.readLong(), input.readLong());
    }

    public static final class Heartbeat {
        public final long id;
        public final long senderWallMs;

        public Heartbeat(long id, long senderWallMs) {
            this.id = id;
            this.senderWallMs = senderWallMs;
        }
    }

    public static final class Ack {
        /** Frame sequence (non-negative) or heartbeat ID (negative). */
        public final long id;
        /** Phone wall clock when the record was fully read. */
        public final long receiverWallMs;

        public Ack(long id, long receiverWallMs) {
            this.id = id;
            this.receiverWallMs = receiverWallMs;
        }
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
