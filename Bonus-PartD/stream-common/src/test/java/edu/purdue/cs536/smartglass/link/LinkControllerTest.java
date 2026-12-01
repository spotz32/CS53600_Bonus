package edu.purdue.cs536.smartglass.link;

import edu.purdue.cs536.smartglass.protocol.StreamProtocol;

import java.io.ByteArrayInputStream;
import java.io.ByteArrayOutputStream;
import java.io.DataInputStream;
import java.io.DataOutputStream;
import java.io.IOException;

/**
 * Standalone regression test for the Part D link controller and protocol v3.
 * Run: javac -d out src/main/java/.../*.java src/test/java/.../LinkControllerTest.java
 *      java -cp out edu.purdue.cs536.smartglass.link.LinkControllerTest
 */
public final class LinkControllerTest {
    private static int checks;

    private static void check(boolean condition, String message) {
        checks++;
        if (!condition) {
            throw new AssertionError(message);
        }
    }

    /** Simulates a 30 Hz camera and a phone that acknowledges after {@code rttMs}. */
    private static int simulate(LinkController link, long startMs, long durationMs, long rttMs,
                                long[] seq) {
        int sent = 0;
        java.util.ArrayDeque<long[]> acks = new java.util.ArrayDeque<>();
        for (long now = startMs; now < startMs + durationMs; now += 33) {
            while (!acks.isEmpty() && acks.peekFirst()[1] <= now) {
                long[] ack = acks.pollFirst();
                link.onAck(ack[0], 0, ack[1]);
            }
            link.evaluate(now);
            if (link.shouldSendFrame(now) == LinkController.Decision.SEND) {
                long id = ++seq[0];
                link.onFrameSent(id, now, now);
                acks.addLast(new long[]{id, now + rttMs});
                sent++;
            }
        }
        return sent;
    }

    private static void pacingReachesTargetFps() {
        LinkController link = new LinkController();
        link.reset();
        link.onConnected(0, false);
        int sent = simulate(link, 0, 10_000, 15, new long[]{0});
        // Part A reached only ~8.8 FPS of its 10 FPS target with a 30 Hz camera.
        check(sent >= 290, "HIGH tier should send ~300 frames in 10 s, sent " + sent);
        check(link.tier() == LinkController.Tier.HIGH, "Healthy link must stay HIGH");
    }

    private static void windowBoundsQueueing() {
        LinkController link = new LinkController();
        link.reset();
        link.onConnected(0, false);
        long now = 0;
        int sends = 0;
        for (int i = 0; i < 10; i++, now += 34) {
            if (link.shouldSendFrame(now) == LinkController.Decision.SEND) {
                link.onFrameSent(i, now, now);
                sends++;
            }
        }
        check(sends == LinkController.Tier.HIGH.windowFrames,
                "Without ACKs only the window may be sent, sent " + sends);
        check(link.totalWindowSkips() > 0, "Skipped frames must be counted");
        check(link.evaluate(now) == LinkController.Tier.GOOD,
                "A saturated window must step down from HIGH");
    }

    private static void livenessDetectsSilentPeer() {
        LinkController link = new LinkController();
        link.reset();
        link.onConnected(0, false);
        link.onFrameSent(1, 0, 0);
        check(!link.livenessExpired(LinkController.LIVENESS_TIMEOUT_MS),
                "Liveness must not expire at the timeout boundary");
        check(link.livenessExpired(LinkController.LIVENESS_TIMEOUT_MS + 1),
                "Unacknowledged frame older than timeout must expire liveness");
        link.onAck(1, 0, 100);
        check(!link.livenessExpired(10_000), "Nothing in flight means nothing to time out");
        check(link.heartbeatDue(10_000), "Idle sender must emit heartbeats");
        link.onHeartbeatSent(-1, 10_000, 10_000);
        check(!link.heartbeatDue(10_100), "Heartbeat resets the idle timer");
        check(link.livenessExpired(10_000 + LinkController.LIVENESS_TIMEOUT_MS + 1),
                "Unanswered heartbeat must expire liveness");
    }

    private static void reconnectRecoversQuickly() {
        LinkController link = new LinkController();
        link.reset();
        link.onConnected(0, false);
        long[] seq = {0};
        simulate(link, 0, 2_000, 15, seq);
        link.onDisconnected();
        link.onConnected(10_000, true);
        check(link.tier() == LinkController.Tier.GOOD, "Resume at GOOD after outage");
        long now = 10_000;
        long goodAt = -1;
        java.util.ArrayDeque<long[]> acks = new java.util.ArrayDeque<>();
        for (; now < 25_000; now += 33) {
            while (!acks.isEmpty() && acks.peekFirst()[1] <= now) {
                long[] ack = acks.pollFirst();
                link.onAck(ack[0], 0, ack[1]);
            }
            if (link.evaluate(now) == LinkController.Tier.HIGH && goodAt < 0) {
                goodAt = now;
            }
            if (link.shouldSendFrame(now) == LinkController.Decision.SEND) {
                link.onFrameSent(++seq[0], now, now);
                acks.addLast(new long[]{seq[0], now + 15});
            }
        }
        // Part A needed ~11 s (POOR -> MODERATE -> GOOD) after every reconnect.
        check(goodAt > 0 && goodAt - 10_000 <= 2_000,
                "Healthy reconnect should be back at HIGH within 2 s, took " + (goodAt - 10_000));
    }

    /**
     * Field replay (capture 3 partD, phone Wi-Fi off): with the peer silent the window fills and
     * the tier fell HIGH -> GOOD -> MODERATE -> POOR before liveness expired, and the reconnect
     * resumed at POOR (4 FPS, 320x240), taking ~3.3 s to return to HIGH.
     */
    private static void silentPeerDoesNotDragResumeTier() {
        LinkController link = new LinkController();
        link.reset();
        link.onConnected(0, false);
        long[] seq = {0};
        simulate(link, 0, 3_000, 10, seq);
        check(link.tier() == LinkController.Tier.HIGH, "Healthy link starts at HIGH");
        long now = 3_000;
        // Phone vanishes: frames are still offered but nothing is acknowledged.
        for (; !link.livenessExpired(now); now += 33) {
            link.evaluate(now);
            if (link.shouldSendFrame(now) == LinkController.Decision.SEND) {
                link.onFrameSent(++seq[0], now, now);
            }
        }
        check(link.tier().ordinal() >= LinkController.Tier.MODERATE.ordinal(),
                "Precondition: the stall steps the tier down, tier=" + link.tier());
        link.onDisconnected();
        long reconnectAt = now + 5_000;
        link.onConnected(reconnectAt, true);
        check(link.tier() == LinkController.Tier.GOOD,
                "Resume at GOOD after a dead-link stall, not " + link.tier());
        long highAt = -1;
        java.util.ArrayDeque<long[]> acks = new java.util.ArrayDeque<>();
        for (now = reconnectAt; now < reconnectAt + 5_000 && highAt < 0; now += 33) {
            while (!acks.isEmpty() && acks.peekFirst()[1] <= now) {
                long[] ack = acks.pollFirst();
                link.onAck(ack[0], 0, ack[1]);
            }
            if (link.evaluate(now) == LinkController.Tier.HIGH) {
                highAt = now;
            }
            if (link.shouldSendFrame(now) == LinkController.Decision.SEND) {
                link.onFrameSent(++seq[0], now, now);
                acks.addLast(new long[]{seq[0], now + 10});
            }
        }
        check(highAt > 0 && highAt - reconnectAt <= 1_500,
                "Back at HIGH within 1.5 s of reconnecting, took " + (highAt - reconnectAt));
    }

    /** Real congestion (slow ACKs keep arriving) must still resume at the lower tier. */
    private static void congestedLinkResumesLow() {
        LinkController link = new LinkController();
        link.reset();
        link.onConnected(0, false);
        long[] seq = {0};
        simulate(link, 0, 6_000, 400, seq);
        LinkController.Tier congested = link.tier();
        check(congested.ordinal() >= LinkController.Tier.MODERATE.ordinal(),
                "400 ms RTT must step down to MODERATE or POOR, tier=" + congested);
        link.onDisconnected();
        link.onConnected(20_000, true);
        check(link.tier().ordinal() >= LinkController.Tier.MODERATE.ordinal(),
                "A congested link must not resume above the tier it was acknowledged at");
    }

    private static void highRttStepsDownAndRecovers() {
        LinkController link = new LinkController();
        link.reset();
        link.onConnected(0, false);
        long[] seq = {0};
        simulate(link, 0, 5_000, 260, seq);
        check(link.tier() != LinkController.Tier.HIGH, "260 ms RTT must leave HIGH");
        simulate(link, 5_000, 20_000, 20, seq);
        check(link.tier() == LinkController.Tier.HIGH, "Low RTT must eventually restore HIGH");
    }

    private static void slowEncoderLeavesHigh() {
        LinkController link = new LinkController();
        link.reset();
        link.onConnected(0, false);
        for (int i = 0; i < 20; i++) {
            link.onEncodeTime(30); // 30 ms of a 33 ms budget: the Air 2 cannot sustain 30 FPS
        }
        link.onAck(-1, 0, 0);
        link.onHeartbeatSent(-1, 0, 0);
        link.onAck(-1, 0, 10);
        check(link.evaluate(2_000) == LinkController.Tier.GOOD, "Slow encoder must leave HIGH");
        for (int t = 2_100; t < 10_000; t += 100) {
            link.onHeartbeatSent(-t, t, t);
            link.onAck(-t, 0, t + 10);
            link.evaluate(t);
        }
        check(link.tier() == LinkController.Tier.GOOD,
                "No upgrade back to HIGH while encoding exceeds 60% of its budget");
        for (int i = 0; i < 30; i++) {
            link.onEncodeTime(9); // Part C median encode time
        }
        for (int t = 10_000; t < 15_000; t += 100) {
            link.onHeartbeatSent(-t, t, t);
            link.onAck(-t, 0, t + 10);
            link.evaluate(t);
        }
        check(link.tier() == LinkController.Tier.HIGH, "Fast encoder restores HIGH");
    }

    private static void protocolRoundTrip() throws IOException {
        ByteArrayOutputStream bytes = new ByteArrayOutputStream();
        DataOutputStream out = new DataOutputStream(bytes);
        StreamProtocol.writePreamble(out);
        StreamProtocol.writeFrame(out, 7, 1234, 640, 480, 0, 0, 70, 10, 1, new byte[]{1, 2, 3});
        StreamProtocol.writeHeartbeat(out, -5, 999);
        StreamProtocol.writeAck(out, 7, 4321);
        DataInputStream in = new DataInputStream(new ByteArrayInputStream(bytes.toByteArray()));
        StreamProtocol.readAndValidatePreamble(in);
        check(StreamProtocol.readRecordType(in) == StreamProtocol.RECORD_FRAME, "frame type");
        StreamProtocol.FrameHeader header = StreamProtocol.readFrameHeader(in);
        check(header.sequence == 7 && header.jpegLength == 3 && header.width == 640, "header");
        in.readFully(new byte[header.jpegLength]);
        check(StreamProtocol.readRecordType(in) == StreamProtocol.RECORD_HEARTBEAT, "hb type");
        check(StreamProtocol.readHeartbeatBody(in).id == -5, "heartbeat id");
        StreamProtocol.Ack ack = StreamProtocol.readAck(in);
        check(ack.id == 7 && ack.receiverWallMs == 4321, "ack");

        ByteArrayOutputStream v2 = new ByteArrayOutputStream();
        DataOutputStream v2out = new DataOutputStream(v2);
        v2out.writeInt(StreamProtocol.MAGIC);
        v2out.writeInt(2);
        try {
            StreamProtocol.readAndValidatePreamble(
                    new DataInputStream(new ByteArrayInputStream(v2.toByteArray())));
            check(false, "Part A (v2) senders must be rejected with a clear error");
        } catch (IOException expected) {
            check(expected.getMessage().contains("version 2"), "version error message");
        }
    }

    public static void main(String[] args) throws IOException {
        pacingReachesTargetFps();
        windowBoundsQueueing();
        livenessDetectsSilentPeer();
        reconnectRecoversQuickly();
        silentPeerDoesNotDragResumeTier();
        congestedLinkResumesLow();
        highRttStepsDownAndRecovers();
        slowEncoderLeavesHigh();
        protocolRoundTrip();
        System.out.println("Link controller tests passed (" + checks + " checks).");
    }
}
