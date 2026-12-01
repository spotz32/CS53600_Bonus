package edu.purdue.cs536.smartglass.receiver;

import edu.purdue.cs536.smartglass.protocol.StreamProtocol;

import java.io.BufferedInputStream;
import java.io.BufferedOutputStream;
import java.io.DataInputStream;
import java.io.DataOutputStream;
import java.io.EOFException;
import java.io.IOException;
import java.net.InetSocketAddress;
import java.net.ServerSocket;
import java.net.Socket;
import java.net.SocketException;
import java.net.SocketTimeoutException;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.atomic.AtomicInteger;
import java.util.concurrent.atomic.AtomicReference;

/**
 * Accepts Air 2 senders and emits complete JPEG frames (protocol v3).
 *
 * <p>Part D changes versus Part A, all motivated by the Part C Wi-Fi disruption runs:
 * <ul>
 *   <li><b>Newest connection wins.</b> Part A served one connection at a time on the accept
 *       thread. When the glasses lost Wi-Fi, the phone never saw a FIN/RST and blocked
 *       forever in {@code read()} on the half-open socket; the reconnecting sender sat in the
 *       accept backlog and video stayed frozen for the rest of every run. Accepting runs on
 *       its own thread and a new sender connection now closes the previous one.</li>
 *   <li><b>Read timeout.</b> The sender emits a heartbeat when idle, so
 *       {@link #READ_TIMEOUT_MS} of silence means the peer is gone.</li>
 *   <li><b>Acknowledgements.</b> Every frame and heartbeat is acknowledged on the same
 *       socket, giving the sender liveness, RTT and an in-flight window.</li>
 * </ul>
 */
final class StreamReceiver implements AutoCloseable {
    static final int READ_TIMEOUT_MS = 3_000;

    interface Listener {
        void onListening(int port);

        void onConnected(int connectionId, String peer);

        void onFrame(int connectionId, LatestFrame frame);

        void onDisconnected(int connectionId, String reason);

        void onError(String message);
    }

    private final Listener listener;
    private final ExecutorService acceptExecutor = Executors.newSingleThreadExecutor();
    private final ExecutorService connectionExecutor = Executors.newCachedThreadPool();
    private final AtomicInteger nextConnectionId = new AtomicInteger();
    private final AtomicReference<Socket> activeSocket = new AtomicReference<>();
    private volatile boolean running;
    private volatile ServerSocket serverSocket;

    StreamReceiver(Listener listener) {
        this.listener = listener;
    }

    synchronized void start(int port) throws IOException {
        if (running) {
            return;
        }
        ServerSocket server = new ServerSocket();
        server.setReuseAddress(true);
        server.bind(new InetSocketAddress(port));
        serverSocket = server;
        running = true;
        acceptExecutor.execute(() -> acceptLoop(server));
        listener.onListening(port);
    }

    synchronized void stop() {
        running = false;
        closeQuietly(activeSocket.getAndSet(null));
        closeQuietly(serverSocket);
        serverSocket = null;
    }

    boolean isRunning() {
        return running;
    }

    private void acceptLoop(ServerSocket server) {
        while (running && !server.isClosed()) {
            try {
                Socket client = server.accept();
                client.setTcpNoDelay(true);
                client.setKeepAlive(true);
                client.setSoTimeout(READ_TIMEOUT_MS);
                int id = nextConnectionId.incrementAndGet();
                Socket previous = activeSocket.getAndSet(client);
                if (previous != null) {
                    // The sender keeps exactly one live connection; a new one proves the
                    // old one is dead (typically half-open after a glasses Wi-Fi drop).
                    closeQuietly(previous);
                }
                connectionExecutor.execute(() -> serve(id, client));
            } catch (IOException error) {
                if (running) {
                    listener.onError("Receiver accept failed: " + readable(error));
                }
            }
        }
    }

    private void serve(int id, Socket client) {
        String peer = String.valueOf(client.getRemoteSocketAddress());
        String reason = "Sender disconnected";
        boolean abnormal = true;
        listener.onConnected(id, peer);
        try (DataInputStream input = new DataInputStream(
                new BufferedInputStream(client.getInputStream(), 128 * 1024));
             DataOutputStream acks = new DataOutputStream(
                     new BufferedOutputStream(client.getOutputStream(), 256))) {
            StreamProtocol.readAndValidatePreamble(input);
            while (running && !client.isClosed()) {
                int type = StreamProtocol.readRecordType(input);
                if (type == StreamProtocol.RECORD_HEARTBEAT) {
                    StreamProtocol.Heartbeat heartbeat = StreamProtocol.readHeartbeatBody(input);
                    StreamProtocol.writeAck(acks, heartbeat.id, System.currentTimeMillis());
                    continue;
                }
                StreamProtocol.FrameHeader header = StreamProtocol.readFrameHeader(input);
                byte[] jpeg = new byte[header.jpegLength];
                input.readFully(jpeg);
                long receivedMs = System.currentTimeMillis();
                // Acknowledge before decoding so the sender's RTT reflects the network.
                StreamProtocol.writeAck(acks, header.sequence, receivedMs);
                listener.onFrame(id, new LatestFrame(
                        jpeg,
                        header.sequence,
                        header.captureTimeMs,
                        receivedMs,
                        header.width,
                        header.height,
                        header.qualityTier,
                        header.jpegQuality,
                        header.targetFps,
                        header.previousSendTimeMs));
            }
        } catch (EOFException eof) {
            reason = "Sender closed the stream";
            abnormal = false;
        } catch (SocketTimeoutException timeout) {
            reason = "Liveness timeout: no data for " + READ_TIMEOUT_MS + " ms";
        } catch (SocketException error) {
            reason = activeSocket.get() != client && running
                    ? "Superseded by a newer sender connection"
                    : readable(error);
        } catch (IOException error) {
            reason = readable(error);
        } finally {
            activeSocket.compareAndSet(client, null);
            closeQuietly(client);
            if (running) {
                listener.onDisconnected(id, reason);
                if (abnormal) {
                    // Same event pairing as Part A so Part C failure counts stay comparable.
                    listener.onError("Receiver socket failed: " + reason);
                }
            }
        }
    }

    private String readable(Throwable error) {
        String message = error.getMessage();
        return message == null || message.trim().isEmpty()
                ? error.getClass().getSimpleName() : message;
    }

    private void closeQuietly(AutoCloseable closeable) {
        if (closeable == null) {
            return;
        }
        try {
            closeable.close();
        } catch (Exception ignored) {
        }
    }

    @Override
    public void close() {
        stop();
        acceptExecutor.shutdownNow();
        connectionExecutor.shutdownNow();
    }
}
