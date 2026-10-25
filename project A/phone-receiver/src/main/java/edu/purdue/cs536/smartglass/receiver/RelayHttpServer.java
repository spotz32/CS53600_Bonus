package edu.purdue.cs536.smartglass.receiver;

import java.io.BufferedInputStream;
import java.io.BufferedOutputStream;
import java.io.BufferedReader;
import java.io.IOException;
import java.io.InputStreamReader;
import java.io.OutputStream;
import java.net.InetSocketAddress;
import java.net.ServerSocket;
import java.net.Socket;
import java.net.SocketException;
import java.nio.charset.StandardCharsets;
import java.util.Locale;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.atomic.AtomicInteger;
import java.util.concurrent.atomic.AtomicReference;

/** Minimal local HTTP/MJPEG server that relays the phone's latest received frame. */
final class RelayHttpServer implements AutoCloseable {
    interface ErrorListener {
        void onRelayError(String message);
    }

    private static final byte[] BOUNDARY = "--frame\r\n".getBytes(StandardCharsets.US_ASCII);

    private final AtomicReference<LatestFrame> latestFrame = new AtomicReference<>();
    private final AtomicInteger clientCount = new AtomicInteger();
    private final Object frameMonitor = new Object();
    private final ExecutorService executor = Executors.newCachedThreadPool();
    private final ErrorListener errorListener;
    private volatile boolean running;
    private volatile ServerSocket serverSocket;

    RelayHttpServer(ErrorListener errorListener) {
        this.errorListener = errorListener;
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
    }

    synchronized void stop() {
        running = false;
        closeQuietly(serverSocket);
        serverSocket = null;
        synchronized (frameMonitor) {
            frameMonitor.notifyAll();
        }
    }

    void publish(LatestFrame frame) {
        latestFrame.set(frame);
        synchronized (frameMonitor) {
            frameMonitor.notifyAll();
        }
    }

    int clientCount() {
        return clientCount.get();
    }

    private void acceptLoop(ServerSocket server) {
        while (running && !server.isClosed()) {
            try {
                Socket client = server.accept();
                client.setTcpNoDelay(true);
                executor.execute(() -> handleClient(client));
            } catch (SocketException error) {
                if (running) {
                    errorListener.onRelayError("Laptop relay socket failed: " + readable(error));
                }
            } catch (IOException error) {
                if (running) {
                    errorListener.onRelayError("Laptop relay failed: " + readable(error));
                }
            }
        }
    }

    private void handleClient(Socket client) {
        clientCount.incrementAndGet();
        try (Socket closeableClient = client) {
            closeableClient.setSoTimeout(5000);
            BufferedReader reader = new BufferedReader(new InputStreamReader(
                    new BufferedInputStream(closeableClient.getInputStream()),
                    StandardCharsets.US_ASCII));
            String requestLine = reader.readLine();
            if (requestLine == null) {
                return;
            }
            String[] parts = requestLine.split(" ");
            String path = parts.length >= 2 ? parts[1] : "/";
            String header;
            while ((header = reader.readLine()) != null && !header.isEmpty()) {
                // Consume request headers.
            }

            OutputStream output = new BufferedOutputStream(closeableClient.getOutputStream());
            if ("/stream".equals(path)) {
                streamFrames(output);
            } else if ("/health".equals(path)) {
                LatestFrame frame = latestFrame.get();
                String json = String.format(Locale.US,
                        "{\"running\":%s,\"latestFrame\":%d,\"clients\":%d}",
                        running,
                        frame == null ? -1 : frame.sequence,
                        clientCount());
                sendFixed(output, "application/json", json);
            } else {
                sendFixed(output, "text/html; charset=utf-8", htmlPage());
            }
        } catch (IOException ignored) {
            // A browser closing or refreshing the stream is normal.
        } finally {
            clientCount.decrementAndGet();
        }
    }

    private void streamFrames(OutputStream output) throws IOException {
        writeAscii(output,
                "HTTP/1.1 200 OK\r\n"
                        + "Cache-Control: no-store, no-cache, must-revalidate\r\n"
                        + "Pragma: no-cache\r\n"
                        + "Connection: close\r\n"
                        + "Content-Type: multipart/x-mixed-replace; boundary=frame\r\n\r\n");
        output.flush();
        long lastSequence = -1;
        while (running) {
            LatestFrame frame = latestFrame.get();
            if (frame == null || frame.sequence == lastSequence) {
                synchronized (frameMonitor) {
                    try {
                        frameMonitor.wait(1500);
                    } catch (InterruptedException interrupted) {
                        Thread.currentThread().interrupt();
                        return;
                    }
                }
                continue;
            }
            output.write(BOUNDARY);
            writeAscii(output,
                    "Content-Type: image/jpeg\r\n"
                            + "Content-Length: " + frame.jpeg.length + "\r\n"
                            + "X-Frame-Sequence: " + frame.sequence + "\r\n\r\n");
            output.write(frame.jpeg);
            output.write("\r\n".getBytes(StandardCharsets.US_ASCII));
            output.flush();
            lastSequence = frame.sequence;
        }
    }

    private void sendFixed(OutputStream output, String contentType, String body) throws IOException {
        byte[] bytes = body.getBytes(StandardCharsets.UTF_8);
        writeAscii(output,
                "HTTP/1.1 200 OK\r\n"
                        + "Cache-Control: no-store\r\n"
                        + "Connection: close\r\n"
                        + "Content-Type: " + contentType + "\r\n"
                        + "Content-Length: " + bytes.length + "\r\n\r\n");
        output.write(bytes);
        output.flush();
    }

    private String htmlPage() {
        return "<!doctype html><html><head><meta charset=\"utf-8\">"
                + "<meta name=\"viewport\" content=\"width=device-width,initial-scale=1\">"
                + "<title>CS 536 Smart Glass Stream</title>"
                + "<style>body{margin:0;background:#0d1420;color:#fff;font-family:sans-serif;"
                + "text-align:center}h1{font-size:1.2rem}img{max-width:100vw;max-height:85vh;"
                + "object-fit:contain;background:#000}</style></head><body>"
                + "<h1>INMO Air 2 → Android phone → laptop</h1>"
                + "<img src=\"/stream\" alt=\"Waiting for live stream\">"
                + "</body></html>";
    }

    private void writeAscii(OutputStream output, String value) throws IOException {
        output.write(value.getBytes(StandardCharsets.US_ASCII));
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

