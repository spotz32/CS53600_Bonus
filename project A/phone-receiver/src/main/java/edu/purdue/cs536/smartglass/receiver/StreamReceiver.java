package edu.purdue.cs536.smartglass.receiver;

import edu.purdue.cs536.smartglass.protocol.StreamProtocol;

import java.io.BufferedInputStream;
import java.io.DataInputStream;
import java.io.EOFException;
import java.io.IOException;
import java.net.InetSocketAddress;
import java.net.ServerSocket;
import java.net.Socket;
import java.net.SocketException;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;

/** Accepts one Air 2 sender at a time and emits complete JPEG frames. */
final class StreamReceiver implements AutoCloseable {
    interface Listener {
        void onListening(int port);

        void onConnected(String peer);

        void onFrame(LatestFrame frame);

        void onDisconnected(String reason);

        void onError(String message);
    }

    private final Listener listener;
    private final ExecutorService executor = Executors.newSingleThreadExecutor();
    private volatile boolean running;
    private volatile ServerSocket serverSocket;
    private volatile Socket activeSocket;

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
        executor.execute(() -> acceptLoop(server));
        listener.onListening(port);
    }

    synchronized void stop() {
        running = false;
        closeQuietly(activeSocket);
        closeQuietly(serverSocket);
        activeSocket = null;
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
                activeSocket = client;
                String peer = String.valueOf(client.getRemoteSocketAddress());
                listener.onConnected(peer);
                readFrames(client);
            } catch (SocketException error) {
                if (running) {
                    listener.onError("Receiver socket failed: " + readable(error));
                }
            } catch (IOException error) {
                if (running) {
                    listener.onError("Receiver failed: " + readable(error));
                }
            } finally {
                closeQuietly(activeSocket);
                activeSocket = null;
            }
        }
    }

    private void readFrames(Socket client) throws IOException {
        String reason = "Sender disconnected";
        try (DataInputStream input = new DataInputStream(
                new BufferedInputStream(client.getInputStream(), 128 * 1024))) {
            StreamProtocol.readAndValidatePreamble(input);
            while (running && !client.isClosed()) {
                StreamProtocol.FrameHeader header = StreamProtocol.readFrameHeader(input);
                byte[] jpeg = new byte[header.jpegLength];
                input.readFully(jpeg);
                listener.onFrame(new LatestFrame(
                        jpeg,
                        header.sequence,
                        header.captureTimeMs,
                        System.currentTimeMillis(),
                        header.width,
                        header.height,
                        header.qualityTier,
                        header.jpegQuality,
                        header.targetFps,
                        header.previousSendTimeMs));
            }
        } catch (EOFException eof) {
            reason = "Sender closed the stream";
        } catch (IOException error) {
            reason = readable(error);
            throw error;
        } finally {
            listener.onDisconnected(reason);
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
        executor.shutdownNow();
    }
}

