package edu.purdue.cs536.smartglass.receiver;

import edu.purdue.cs536.smartglass.protocol.StreamProtocol;

import java.io.DataInputStream;
import java.io.DataOutputStream;
import java.net.Socket;
import java.util.concurrent.atomic.AtomicLong;

/**
 * Standalone regression test replaying the Part C glasses Wi-Fi drop (half-open socket, then
 * reconnect) and a silent sender. Part A delivered 0/20 frames after the reconnect.
 * Run from Bonus-PartD (Git Bash), with JBR = Android Studio jbr/bin:
 *   R=src/main/java/edu/purdue/cs536/smartglass
 *   "$JBR/javac" -d /tmp/rx stream-common/$R/protocol/StreamProtocol.java
 *       phone-receiver/$R/receiver/StreamReceiver.java phone-receiver/$R/receiver/LatestFrame.java
 *       phone-receiver/src/test/java/edu/purdue/cs536/smartglass/receiver/StreamReceiverTakeoverTest.java
 *   "$JBR/java" -cp /tmp/rx edu.purdue.cs536.smartglass.receiver.StreamReceiverTakeoverTest 15536
 */
public final class StreamReceiverTakeoverTest {
    static final long T0 = System.currentTimeMillis();
    static final AtomicLong framesFromB = new AtomicLong();
    static volatile long firstFrameFromBMs = -1;
    static volatile String lastDisconnect = "";
    static volatile long lastDisconnectMs = -1;
    static volatile int bId = -1;

    static long t() { return System.currentTimeMillis() - T0; }

    public static void main(String[] args) throws Exception {
        int port = Integer.parseInt(args[0]);
        StreamReceiver receiver = new StreamReceiver(new StreamReceiver.Listener() {
            public void onListening(int p) { }
            public void onConnected(int id, String peer) { System.out.println(t() + " ms CONNECTED id=" + id); }
            public void onFrame(int id, LatestFrame f) {
                if (id == bId) {
                    if (firstFrameFromBMs < 0) { firstFrameFromBMs = t(); }
                    framesFromB.incrementAndGet();
                }
            }
            public void onDisconnected(int id, String reason) {
                lastDisconnect = "id=" + id + " " + reason; lastDisconnectMs = t();
                System.out.println(t() + " ms DISCONNECTED " + lastDisconnect);
            }
            public void onError(String m) { }
        });
        receiver.start(port);

        // Glasses connection A streams, then its Wi-Fi drops: no FIN/RST ever reaches the phone.
        Socket a = new Socket("127.0.0.1", port);
        DataOutputStream aOut = new DataOutputStream(a.getOutputStream());
        DataInputStream aIn = new DataInputStream(a.getInputStream());
        StreamProtocol.writePreamble(aOut);
        for (int i = 1; i <= 5; i++) {
            StreamProtocol.writeFrame(aOut, i, 0, 4, 4, 0, 0, 70, 10, 0, new byte[]{1, 2, 3});
            StreamProtocol.Ack ack = StreamProtocol.readAck(aIn);
            if (ack.id != i) throw new AssertionError("ack mismatch");
        }
        System.out.println(t() + " ms A sent 5 frames, all ACKed; A now silent (half-open)");
        Thread.sleep(500);

        // Glasses reconnect as B after Wi-Fi returns.
        long bStart = t();
        Socket b = new Socket("127.0.0.1", port);
        bId = 2;
        DataOutputStream bOut = new DataOutputStream(b.getOutputStream());
        StreamProtocol.writePreamble(bOut);
        for (int i = 6; i <= 25; i++) {
            StreamProtocol.writeFrame(bOut, i, 0, 4, 4, 0, 0, 70, 10, 0, new byte[]{1, 2, 3});
            Thread.sleep(100);
        }
        System.out.println("B frames delivered: " + framesFromB.get() + "/20; first after "
                + (firstFrameFromBMs - bStart) + " ms");
        // B now also goes silent (no heartbeats): read timeout must fire in ~3 s.
        long silentAt = t();
        Thread.sleep(StreamReceiver.READ_TIMEOUT_MS + 1500);
        System.out.println("Silent-peer detection: " + lastDisconnect + " after "
                + (lastDisconnectMs - silentAt) + " ms");
        boolean ok = framesFromB.get() == 20 && firstFrameFromBMs - bStart < 500
                && lastDisconnect.contains("Liveness timeout")
                && lastDisconnectMs - silentAt < StreamReceiver.READ_TIMEOUT_MS + 1000;
        receiver.close();
        a.close();
        b.close();
        System.out.println(ok ? "PART D RECEIVER: PASS" : "PART D RECEIVER: FAIL");
        System.exit(ok ? 0 : 1);
    }
}
