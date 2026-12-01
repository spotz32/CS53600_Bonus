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
import java.net.URI;
import java.net.URLDecoder;
import java.util.HashMap;
import java.util.Map;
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
    private final AtomicReference<String> statusJson = new AtomicReference<>(
            "{\"state\":\"Receiver starting\",\"metrics\":\"Waiting for state\","
                    + "\"elapsed\":\"00:00\",\"frames\":0}");
    private final AtomicInteger clientCount = new AtomicInteger();
    private final Object frameMonitor = new Object();
    private final ExecutorService executor = Executors.newCachedThreadPool();
    private final ErrorListener errorListener;
    private final RecognitionControl recognition;
    private volatile boolean running;
    private volatile ServerSocket serverSocket;

    RelayHttpServer(ErrorListener errorListener, RecognitionControl recognition) {
        this.errorListener = errorListener;
        this.recognition = recognition;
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

    void publishStatus(
            String state,
            String metrics,
            String elapsed,
            long frames,
            long dropped,
            long stalls,
            long disconnects,
            double fps,
            double mbps,
            long clockDeltaMs,
            String peer,
            boolean connected,
            long lastFrameAgeMs,
            double currentFps
    ) {
        // Part A fields are unchanged so the Part C collector works as-is; Part D appends
        // connection truth (connected, lastFrameAgeMs) and a 1 s windowed FPS.
        statusJson.set(String.format(Locale.US,
                "{\"running\":%s,\"state\":\"%s\",\"metrics\":\"%s\","
                        + "\"elapsed\":\"%s\",\"frames\":%d,\"dropped\":%d,"
                        + "\"stalls\":%d,\"disconnects\":%d,\"fps\":%.1f,"
                        + "\"mbps\":%.2f,\"clockDeltaMs\":%d,\"peer\":\"%s\","
                        + "\"connected\":%s,\"lastFrameAgeMs\":%d,\"currentFps\":%.1f,"
                        + "\"build\":\"PartD\",\"protocolVersion\":%d}",
                running, jsonEscape(state), jsonEscape(metrics), jsonEscape(elapsed),
                frames, dropped, stalls, disconnects, fps, mbps, clockDeltaMs,
                jsonEscape(peer), connected, lastFrameAgeMs, currentFps,
                edu.purdue.cs536.smartglass.protocol.StreamProtocol.VERSION));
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
            URI uri = URI.create(path);
            path = uri.getPath();
            String header;
            while ((header = reader.readLine()) != null && !header.isEmpty()) {
                // Consume request headers.
            }

            OutputStream output = new BufferedOutputStream(closeableClient.getOutputStream());
            if (path.startsWith("/recognition")) {
                if ("POST".equals(parts[0])) {
                    if ("/recognition/on".equals(path)) { recognition.setEnabled(true); }
                    else if ("/recognition/off".equals(path)) { recognition.setEnabled(false); }
                    else if ("/recognition/toggle".equals(path)) { recognition.toggle(); }

                }
                sendFixed(output, "application/json", recognition.json(uri.getRawQuery()));
            } else if ("/stream".equals(path)) {
                streamFrames(output);
            } else if ("/health".equals(path) || "/status".equals(path)) {
                sendFixed(output, "application/json", statusJson.get());
            } else {
                sendFixed(output, "text/html; charset=utf-8", htmlPage());
            }
        } catch (IOException | IllegalArgumentException ignored) {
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
                + "text-align:center}main{max-width:1100px;margin:auto;padding:12px}"
                + "h1{font-size:1.2rem;margin:4px}.state{color:#7ae7c7;font-size:1rem}"
                + ".elapsed{font-size:2rem;font-variant-numeric:tabular-nums;margin:8px}"
                + "img{width:100%;max-height:72vh;object-fit:contain;background:#000}"
                + ".metrics{color:#d0d7e2;font-family:monospace;white-space:pre-wrap;margin:8px}"
                + "</style></head><body><main>"
                + "<h1>INMO Air 2 &rarr; Android phone &rarr; laptop</h1>"
                + "<div id=\"state\" class=\"state\">Waiting for receiver state</div>"
                + "<div id=\"elapsed\" class=\"elapsed\">00:00</div>"
                + "<img src=\"/stream\" alt=\"Waiting for live stream\">"
                + "<div id=\"metrics\" class=\"metrics\">Waiting for metrics</div>"
                + "<script>async function refresh(){try{const r=await fetch('/status',"
                + "{cache:'no-store'});const s=await r.json();"
                + "document.getElementById('state').textContent=s.state;"
                + "document.getElementById('elapsed').textContent=s.elapsed;"
                + "document.getElementById('metrics').textContent=s.metrics;"
                + "}catch(e){document.getElementById('state').textContent='Phone relay unavailable';}}"
                + "setInterval(refresh,1000);refresh();</script></main></body></html>";
    }

    private String jsonEscape(String value) {
        if (value == null) {
            return "";
        }
        return value.replace("\\", "\\\\")
                .replace("\"", "\\\"")
                .replace("\r", "\\r")
                .replace("\n", "\\n");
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

