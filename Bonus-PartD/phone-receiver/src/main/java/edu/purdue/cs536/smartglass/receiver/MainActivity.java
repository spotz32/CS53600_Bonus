package edu.purdue.cs536.smartglass.receiver;

import android.app.Activity;
import android.annotation.SuppressLint;
import android.content.Intent;
import android.content.SharedPreferences;
import android.graphics.Bitmap;
import android.graphics.BitmapFactory;
import android.graphics.Color;
import android.net.wifi.WifiManager;
import android.os.Build;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.os.SystemClock;
import android.text.InputType;
import android.view.Gravity;
import android.view.View;
import android.view.WindowManager;
import android.widget.Button;
import android.widget.EditText;
import android.widget.ImageView;
import android.widget.LinearLayout;
import android.widget.TextView;
import android.widget.Toast;
import android.widget.Spinner;
import android.widget.ArrayAdapter;
import android.widget.AdapterView;

import java.net.Inet4Address;
import java.net.InetAddress;
import java.net.NetworkInterface;
import java.util.ArrayList;
import java.util.Collections;
import java.util.List;
import java.util.Locale;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.atomic.AtomicBoolean;
import java.util.concurrent.atomic.AtomicLong;
import java.util.concurrent.atomic.AtomicReference;

/** Receives Air 2 JPEG frames, displays them, and relays them to a laptop browser. */
@SuppressLint("SetTextI18n") // This technical prototype intentionally displays live numeric state.
public final class MainActivity extends Activity
        implements StreamReceiver.Listener, RelayHttpServer.ErrorListener {
    private static final long STALL_THRESHOLD_MS = 500;
    /** Status reports STALLED once the newest frame is older than this. */
    private static final long STALLED_REPORT_MS = 1_000;

    private final Handler mainHandler = new Handler(Looper.getMainLooper());
    private final AtomicLong receivedFrames = new AtomicLong();
    private final AtomicLong receivedBytes = new AtomicLong();
    private final AtomicLong droppedFrames = new AtomicLong();
    private final AtomicLong stalls = new AtomicLong();
    private final AtomicLong disconnects = new AtomicLong();
    private final AtomicReference<DecodedFrame> pendingFrame = new AtomicReference<>();
    private final AtomicBoolean renderPosted = new AtomicBoolean(false);
    /**
     * JPEG decoding runs on its own thread and always takes the newest frame. In Part A it ran
     * on the socket-reading thread, so a slow decode (p95 15 ms on an idle phone) delayed the
     * next read; at 30 FPS that would queue latency in TCP instead of skipping a stale frame.
     */
    private final ExecutorService decodeExecutor = Executors.newSingleThreadExecutor();
    private final AtomicReference<LatestFrame> pendingDecode = new AtomicReference<>();
    private final AtomicLong decodeSkips = new AtomicLong();
    private WifiManager.WifiLock wifiLock;

    private ImageView videoView;
    private EditText streamPortInput;
    private EditText relayPortInput;
    private Button startButton;
    private Button stopButton;
    private Button statsButton;
    private Button setupButton;
    private LinearLayout setupPanel;
    private TextView addressText;
    private TextView statusText;
    private TextView statsText;
    private boolean setupCollapsed;
    private boolean autoCollapsedForConnection;
    private final RecognitionControl recognition = new RecognitionControl();
    private PhoneGestureRecognizer phoneRecognizer;
    private Spinner recognitionSelector;
    private TextView recognitionText;
    private int recognitionSelection;

    private StreamReceiver receiver;
    private RelayHttpServer relay;
    private SessionLogger logger;
    private SharedPreferences preferences;
    private Bitmap displayedBitmap;

    /** Associates UI rendering with the network frame that produced the bitmap. */
    private static final class DecodedFrame {
        final Bitmap bitmap;
        final long sequence;
        final int jpegBytes;
        final long receiveTimeMs;
        final long decodedElapsedMs;

        DecodedFrame(
                Bitmap bitmap,
                long sequence,
                int jpegBytes,
                long receiveTimeMs,
                long decodedElapsedMs
        ) {
            this.bitmap = bitmap;
            this.sequence = sequence;
            this.jpegBytes = jpegBytes;
            this.receiveTimeMs = receiveTimeMs;
            this.decodedElapsedMs = decodedElapsedMs;
        }
    }
    private volatile long serviceStartedMs;
    private volatile long lastFrameElapsedMs;
    private volatile long previousSequence = -1;
    private volatile long lastClockDeltaMs;
    private volatile String peer = "none";
    private volatile int currentConnectionId;
    private volatile boolean glassesConnected;
    private long lastStatsFrames;
    private long lastStatsElapsedMs;
    private double currentFps;
    private volatile String adaptiveTier = "UNKNOWN";
    private volatile int senderJpegQuality;
    private volatile int senderTargetFps;
    private volatile int senderSendTimeMs;
    private volatile String senderFrameSize = "unknown";

    private final Runnable statsUpdater = new Runnable() {
        @Override
        public void run() {
            updateStats();
            mainHandler.postDelayed(this, 1000);
        }
    };

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        getWindow().addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);
        preferences = getSharedPreferences("receiver", MODE_PRIVATE);
        logger = new SessionLogger(this);
        receiver = new StreamReceiver(this);
        relay = new RelayHttpServer(this, recognition);
        buildInterface();
        applyIntentConfiguration(getIntent());
        phoneRecognizer = new PhoneGestureRecognizer(this, recognition);
        refreshAddresses();
        mainHandler.post(statsUpdater);
        logger.log("APP_STARTED", -1, 0,
                Build.MANUFACTURER + " " + Build.MODEL
                        + "; Android=" + Build.VERSION.RELEASE
                        + "; build=PartD; protocol="
                        + edu.purdue.cs536.smartglass.protocol.StreamProtocol.VERSION
                        + "; log=" + logger.path());
        if (getIntent().getBooleanExtra("auto_start", false)) {
            startServices();
        }
    }

    private void buildInterface() {
        LinearLayout root = new LinearLayout(this);
        root.setOrientation(LinearLayout.VERTICAL);
        root.setBackgroundColor(Color.rgb(13, 20, 32));

        videoView = new ImageView(this);
        videoView.setBackgroundColor(Color.BLACK);
        videoView.setScaleType(ImageView.ScaleType.FIT_CENTER);
        videoView.setContentDescription("Live frames received from the INMO Air 2");
        root.addView(videoView, new LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT, 0, 1f));

        LinearLayout controls = new LinearLayout(this);
        controls.setOrientation(LinearLayout.VERTICAL);
        controls.setPadding(dp(12), dp(8), dp(12), dp(8));

        setupButton = new Button(this);
        setupButton.setText("Hide receiver & relay");
        setupButton.setOnClickListener(view -> setSetupCollapsed(!setupCollapsed));
        controls.addView(setupButton, new LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT, dp(42)));

        setupPanel = new LinearLayout(this);
        setupPanel.setOrientation(LinearLayout.VERTICAL);

        TextView title = text(getString(R.string.receiver_title), 20, Color.WHITE);
        title.setGravity(Gravity.CENTER);
        setupPanel.addView(title, matchWrap());

        addressText = text("Detecting local addresses…", 13, Color.LTGRAY);
        addressText.setTextIsSelectable(true);
        setupPanel.addView(addressText, matchWrap());

        LinearLayout portRow = new LinearLayout(this);
        portRow.setOrientation(LinearLayout.HORIZONTAL);
        streamPortInput = input(
                Integer.toString(preferences.getInt("stream_port", 5000)),
                getString(R.string.stream_port_hint));
        relayPortInput = input(
                Integer.toString(preferences.getInt("relay_port", 8081)),
                getString(R.string.relay_port_hint));
        streamPortInput.setInputType(InputType.TYPE_CLASS_NUMBER);
        relayPortInput.setInputType(InputType.TYPE_CLASS_NUMBER);
        portRow.addView(streamPortInput, new LinearLayout.LayoutParams(0, dp(48), 1f));
        portRow.addView(relayPortInput, new LinearLayout.LayoutParams(0, dp(48), 1f));
        setupPanel.addView(portRow, matchWrap());

        LinearLayout buttonRow = new LinearLayout(this);
        buttonRow.setOrientation(LinearLayout.HORIZONTAL);
        startButton = new Button(this);
        startButton.setText(R.string.start_receiver);
        startButton.setOnClickListener(view -> startServices());
        stopButton = new Button(this);
        stopButton.setText(R.string.stop_receiver);
        stopButton.setEnabled(false);
        stopButton.setOnClickListener(view -> stopServices("Stopped by user"));
        buttonRow.addView(startButton, new LinearLayout.LayoutParams(0, dp(48), 1f));
        buttonRow.addView(stopButton, new LinearLayout.LayoutParams(0, dp(48), 1f));
        setupPanel.addView(buttonRow, matchWrap());
        controls.addView(setupPanel, matchWrap());

        recognitionSelector = new Spinner(this);
        ArrayAdapter<String> recognitionOptions = new ArrayAdapter<>(this,
                android.R.layout.simple_spinner_item,
                new String[]{"Gesture recognition: Off", "Gesture recognition: On"});
        recognitionOptions.setDropDownViewResource(android.R.layout.simple_spinner_dropdown_item);
        recognitionSelector.setAdapter(recognitionOptions);
        recognitionSelector.setContentDescription("Gesture recognition on or off");
        recognitionSelector.setOnItemSelectedListener(new AdapterView.OnItemSelectedListener() {
            @Override public void onItemSelected(AdapterView<?> parent, View view, int position, long id) {
                if (position != recognitionSelection) {
                    recognitionSelection = position;
                    recognition.setEnabled(position == 1);
                    recognitionText.setText(recognition.displayText());
                }
            }
            @Override public void onNothingSelected(AdapterView<?> parent) { }
        });
        controls.addView(recognitionSelector, matchWrap());
        recognitionText = text("Gesture recognition off", 19, Color.rgb(122, 231, 199));
        controls.addView(recognitionText, matchWrap());

        statusText = text("Receiver stopped", 15, Color.rgb(122, 231, 199));
        statsButton = new Button(this);
        statsButton.setText("Show stats");
        statsText = text("Elapsed: 00:00 | Frames: 0 | 0.0 FPS | 0.00 Mbps",
                13, Color.LTGRAY);
        statsText.setVisibility(View.GONE);
        statsButton.setOnClickListener(view -> toggleStats());
        controls.addView(statusText, matchWrap());
        controls.addView(statsButton, new LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT, dp(42)));
        controls.addView(statsText, matchWrap());

        root.addView(controls, new LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT,
                LinearLayout.LayoutParams.WRAP_CONTENT));
        setContentView(root);
    }

    private void toggleStats() {
        boolean show = statsText.getVisibility() != View.VISIBLE;
        statsText.setVisibility(show ? View.VISIBLE : View.GONE);
        statsButton.setText(show ? "Hide stats" : "Show stats");
    }

    private void setSetupCollapsed(boolean collapsed) {
        setupCollapsed = collapsed;
        setupPanel.setVisibility(collapsed ? View.GONE : View.VISIBLE);
        setupButton.setText(collapsed ? "Show receiver & relay" : "Hide receiver & relay");
    }

    private void applyIntentConfiguration(Intent intent) {
        if (intent == null) {
            return;
        }
        int streamPort = intent.getIntExtra("stream_port", -1);
        int relayPort = intent.getIntExtra("relay_port", -1);
        recognition.setEnabled(intent.getBooleanExtra("recognition_enabled", false));
        recognitionSelection = recognition.isEnabled() ? 1 : 0;
        recognitionSelector.setSelection(recognitionSelection);
        if (streamPort > 0) {
            streamPortInput.setText(Integer.toString(streamPort));
        }
        if (relayPort > 0) {
            relayPortInput.setText(Integer.toString(relayPort));
        }
    }

    private void startServices() {
        if (receiver.isRunning()) {
            return;
        }
        int streamPort = parsePort(streamPortInput.getText().toString(), "Glasses port");
        int relayPort = parsePort(relayPortInput.getText().toString(), "Laptop port");
        if (streamPort < 1 || relayPort < 1) {
            return;
        }
        if (streamPort == relayPort) {
            showError("The glasses and laptop ports must be different.");
            return;
        }
        try {
            relay.start(relayPort);
            receiver.start(streamPort);
            preferences.edit()
                    .putInt("stream_port", streamPort)
                    .putInt("relay_port", relayPort)
                    .apply();
            resetSessionCounters();
            acquireWifiLock();
            serviceStartedMs = SystemClock.elapsedRealtime();
            startButton.setEnabled(false);
            stopButton.setEnabled(true);
            streamPortInput.setEnabled(false);
            relayPortInput.setEnabled(false);
            statusText.setText("Listening for glasses on port " + streamPort);
            refreshAddresses();
            logger.log("SERVICES_STARTED", -1, 0,
                    "stream_port=" + streamPort + ";relay_port=" + relayPort);
        } catch (Exception error) {
            relay.stop();
            receiver.stop();
            showError("Could not start receiver: " + readable(error));
            logger.log("START_ERROR", -1, 0, readable(error));
        }
    }

    private void stopServices(String reason) {
        receiver.stop();
        relay.stop();
        releaseWifiLock();
        logger.log("SERVICES_STOPPED", receivedFrames.get(), receivedBytes.get(), reason);
        statusText.setText(reason);
        startButton.setEnabled(true);
        stopButton.setEnabled(false);
        streamPortInput.setEnabled(true);
        relayPortInput.setEnabled(true);
    }

    /** Low-latency Wi-Fi while receiving; see the sender for the Part C evidence. */
    @SuppressWarnings("deprecation") // FULL_HIGH_PERF fallback for API < 29.
    private void acquireWifiLock() {
        try {
            if (wifiLock == null) {
                WifiManager wifi = (WifiManager) getApplicationContext()
                        .getSystemService(WIFI_SERVICE);
                if (wifi == null) {
                    return;
                }
                int mode = Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q
                        ? WifiManager.WIFI_MODE_FULL_LOW_LATENCY
                        : WifiManager.WIFI_MODE_FULL_HIGH_PERF;
                wifiLock = wifi.createWifiLock(mode, "CS536Receiver:stream");
                wifiLock.setReferenceCounted(false);
            }
            wifiLock.acquire();
        } catch (RuntimeException error) {
            logger.log("WIFI_LOCK_ERROR", -1, 0, readable(error));
        }
    }

    private void releaseWifiLock() {
        try {
            if (wifiLock != null && wifiLock.isHeld()) {
                wifiLock.release();
            }
        } catch (RuntimeException ignored) {
        }
    }

    private void resetSessionCounters() {
        receivedFrames.set(0);
        receivedBytes.set(0);
        droppedFrames.set(0);
        decodeSkips.set(0);
        stalls.set(0);
        disconnects.set(0);
        autoCollapsedForConnection = false;
        previousSequence = -1;
        lastFrameElapsedMs = 0;
        lastClockDeltaMs = 0;
        peer = "none";
        glassesConnected = false;
        lastStatsFrames = 0;
        lastStatsElapsedMs = 0;
        currentFps = 0;
        adaptiveTier = "UNKNOWN";
        senderJpegQuality = 0;
        senderTargetFps = 0;
        senderSendTimeMs = 0;
        senderFrameSize = "unknown";
    }

    @Override
    public void onListening(int port) {
        runOnUiThread(() -> statusText.setText("Listening for glasses on port " + port));
    }

    @Override
    public void onConnected(int connectionId, String connectedPeer) {
        currentConnectionId = connectionId;
        glassesConnected = true;
        peer = connectedPeer;
        logger.log("GLASSES_CONNECTED", -1, 0, connectedPeer + ";connection=" + connectionId);
        runOnUiThread(() -> {
            statusText.setText("Glasses connected: " + connectedPeer);
            if (!autoCollapsedForConnection) {
                autoCollapsedForConnection = true;
                setSetupCollapsed(true);
            }
        });
    }

    @Override
    public void onFrame(int connectionId, LatestFrame frame) {
        if (connectionId != currentConnectionId) {
            return; // A superseded connection may finish reading one last frame.
        }
        long nowElapsed = SystemClock.elapsedRealtime();
        long previousFrameTime = lastFrameElapsedMs;
        long gapMs = previousFrameTime == 0 ? 0 : nowElapsed - previousFrameTime;
        lastFrameElapsedMs = nowElapsed;
        if (gapMs > STALL_THRESHOLD_MS) {
            stalls.incrementAndGet();
        }
        long priorSequence = previousSequence;
        if (priorSequence >= 0 && frame.sequence > priorSequence + 1) {
            droppedFrames.addAndGet(frame.sequence - priorSequence - 1);
        }
        previousSequence = frame.sequence;
        receivedFrames.incrementAndGet();
        receivedBytes.addAndGet(frame.jpeg.length);
        lastClockDeltaMs = frame.receiveTimeMs - frame.captureTimeMs;
        String nextTier = edu.purdue.cs536.smartglass.link.LinkController.Tier.labelOf(
                frame.qualityTier);
        boolean tierChanged = !nextTier.equals(adaptiveTier);
        adaptiveTier = nextTier;
        senderJpegQuality = frame.jpegQuality;
        senderTargetFps = frame.targetFps;
        senderSendTimeMs = frame.senderSendTimeMs;
        senderFrameSize = frame.width + "x" + frame.height;
        relay.publish(frame);
        phoneRecognizer.offer(frame);
        logger.log("FRAME_RECEIVED", frame.sequence, frame.jpeg.length,
                "clock_delta_ms=" + lastClockDeltaMs
                        + ";gap_ms=" + gapMs
                        + ";tier=" + adaptiveTier
                        + ";quality=" + senderJpegQuality
                        + ";target_fps=" + senderTargetFps
                        + ";sender_send_ms=" + senderSendTimeMs
                        + ";size=" + senderFrameSize);
        if (tierChanged) {
            logger.log("QUALITY_CHANGED", frame.sequence, frame.jpeg.length, adaptiveTier);
        }
        if (pendingDecode.getAndSet(frame) == null) {
            decodeExecutor.execute(this::decodePendingFrames);
        } else {
            decodeSkips.incrementAndGet();
        }
    }

    private void decodePendingFrames() {
        LatestFrame next;
        while ((next = pendingDecode.getAndSet(null)) != null) {
            queueFrameForDisplay(next);
        }
    }

    private void queueFrameForDisplay(LatestFrame frame) {
        long decodeStartedMs = SystemClock.elapsedRealtime();
        BitmapFactory.Options options = new BitmapFactory.Options();
        options.inPreferredConfig = Bitmap.Config.RGB_565;
        Bitmap bitmap = BitmapFactory.decodeByteArray(
                frame.jpeg, 0, frame.jpeg.length, options);
        if (bitmap == null) {
            logger.log("DECODE_ERROR", frame.sequence, frame.jpeg.length,
                    "BitmapFactory returned null");
            return;
        }
        long decodedElapsedMs = SystemClock.elapsedRealtime();
        logger.log("FRAME_DECODED", frame.sequence, frame.jpeg.length,
                "decode_ms=" + (decodedElapsedMs - decodeStartedMs));
        DecodedFrame decoded = new DecodedFrame(
                bitmap, frame.sequence, frame.jpeg.length,
                frame.receiveTimeMs, decodedElapsedMs);
        DecodedFrame replaced = pendingFrame.getAndSet(decoded);
        if (replaced != null && replaced.bitmap != displayedBitmap) {
            replaced.bitmap.recycle();
        }
        if (renderPosted.compareAndSet(false, true)) {
            runOnUiThread(this::renderLatestFrame);
        }
    }

    private void renderLatestFrame() {
        DecodedFrame frame = pendingFrame.getAndSet(null);
        Bitmap next = frame == null ? null : frame.bitmap;
        if (next != null) {
            Bitmap previous = displayedBitmap;
            displayedBitmap = next;
            videoView.setImageBitmap(next);
            logger.log("FRAME_DISPLAYED", frame.sequence, frame.jpegBytes,
                    "receive_to_display_ms="
                            + Math.max(0, System.currentTimeMillis() - frame.receiveTimeMs)
                            + ";decode_to_display_ms="
                            + Math.max(0, SystemClock.elapsedRealtime() - frame.decodedElapsedMs));
            if (previous != null && previous != next && !previous.isRecycled()) {
                previous.recycle();
            }
        }
        renderPosted.set(false);
        if (pendingFrame.get() != null && renderPosted.compareAndSet(false, true)) {
            runOnUiThread(this::renderLatestFrame);
        }
    }

    @Override
    public void onDisconnected(int connectionId, String reason) {
        disconnects.incrementAndGet();
        logger.log("GLASSES_DISCONNECTED", previousSequence, 0,
                reason + ";connection=" + connectionId);
        if (connectionId != currentConnectionId) {
            return; // A newer connection is already live; keep its status.
        }
        glassesConnected = false;
        runOnUiThread(() -> {
            statusText.setText("Glasses disconnected; still listening: " + reason);
        });
    }

    @Override
    public void onError(String message) {
        logger.log("RECEIVER_ERROR", previousSequence, 0, message);
    }

    @Override
    public void onRelayError(String message) {
        logger.log("RELAY_ERROR", previousSequence, 0, message);
        runOnUiThread(() -> Toast.makeText(this, message, Toast.LENGTH_LONG).show());
    }

    private void updateStats() {
        int selected = recognition.isEnabled() ? 1 : 0;
        if (recognitionSelection != selected) {
            recognitionSelection = selected;
            recognitionSelector.setSelection(selected);
        }
        recognitionText.setText(recognition.displayText());
        long frames = receivedFrames.get();
        long bytes = receivedBytes.get();
        long nowElapsed = SystemClock.elapsedRealtime();
        long elapsedMs = serviceStartedMs == 0
                ? 0 : Math.max(1, nowElapsed - serviceStartedMs);
        double fps = elapsedMs == 0 ? 0 : frames * 1000.0 / elapsedMs;
        if (elapsedMs > lastStatsElapsedMs) {
            currentFps = (frames - lastStatsFrames) * 1000.0 / (elapsedMs - lastStatsElapsedMs);
        }
        lastStatsFrames = frames;
        lastStatsElapsedMs = elapsedMs;
        long lastFrame = lastFrameElapsedMs;
        long frameAgeMs = lastFrame == 0 ? -1 : nowElapsed - lastFrame;
        if (glassesConnected) {
            // Part A kept showing "Glasses connected | Adaptive GOOD" through a 145 s freeze.
            statusText.setText(frameAgeMs > STALLED_REPORT_MS || frameAgeMs < 0
                    ? String.format(Locale.US, "STALLED: no frame for %.1f s | %s",
                            frameAgeMs < 0 ? 0 : frameAgeMs / 1000.0, peer)
                    : "Glasses connected: " + peer + " | Adaptive " + adaptiveTier);
        }
        double mbps = elapsedMs == 0 ? 0 : bytes * 8.0 / elapsedMs / 1000.0;
        String elapsed = formatElapsed(elapsedMs);
        String metrics = String.format(Locale.US,
                "Elapsed: %s | Network: %s Q%d %d FPS | %s | sender send: %d ms"
                        + " | Frames: %d | Dropped: %d | Stalls: %d | now %.1f FPS (avg %.1f)"
                        + " | %.2f Mbps | frame age: %d ms | decode skips: %d"
                        + " | clock delta: %d ms | laptop clients: %d",
                elapsed, adaptiveTier, senderJpegQuality, senderTargetFps,
                senderFrameSize, senderSendTimeMs,
                frames, droppedFrames.get(), stalls.get(), currentFps, fps, mbps,
                frameAgeMs, decodeSkips.get(), lastClockDeltaMs, relay.clientCount());
        statsText.setText(metrics);
        relay.publishStatus(
                statusText.getText().toString(), metrics, elapsed, frames,
                droppedFrames.get(), stalls.get(), disconnects.get(), fps, mbps,
                lastClockDeltaMs, peer, glassesConnected, frameAgeMs, currentFps);
    }

    private String formatElapsed(long elapsedMs) {
        long totalSeconds = elapsedMs / 1000;
        long hours = totalSeconds / 3600;
        long minutes = (totalSeconds % 3600) / 60;
        long seconds = totalSeconds % 60;
        return hours > 0
                ? String.format(Locale.US, "%02d:%02d:%02d", hours, minutes, seconds)
                : String.format(Locale.US, "%02d:%02d", minutes, seconds);
    }

    private void refreshAddresses() {
        int streamPort = parsePortSilently(streamPortInput.getText().toString(), 5000);
        int relayPort = parsePortSilently(relayPortInput.getText().toString(), 8081);
        List<String> addresses = localIpv4Addresses();
        if (addresses.isEmpty()) {
            addressText.setText("No LAN IPv4 address found. Connect Wi-Fi or enable hotspot.");
            return;
        }
        StringBuilder text = new StringBuilder();
        for (String entry : addresses) {
            String ip = entry.substring(entry.indexOf('=') + 1);
            if (text.length() > 0) {
                text.append('\n');
            }
            text.append(entry)
                    .append(" | glasses: ").append(ip).append(':').append(streamPort)
                    .append(" | laptop: http://").append(ip).append(':').append(relayPort).append('/');
        }
        addressText.setText(text.toString());
    }

    private List<String> localIpv4Addresses() {
        List<String> result = new ArrayList<>();
        try {
            List<NetworkInterface> interfaces = Collections.list(NetworkInterface.getNetworkInterfaces());
            for (NetworkInterface network : interfaces) {
                if (!network.isUp() || network.isLoopback()) {
                    continue;
                }
                for (InetAddress address : Collections.list(network.getInetAddresses())) {
                    if (address instanceof Inet4Address && !address.isLoopbackAddress()) {
                        result.add(network.getName() + "=" + address.getHostAddress());
                    }
                }
            }
        } catch (Exception error) {
            logger.log("ADDRESS_ERROR", -1, 0, readable(error));
        }
        return result;
    }

    private int parsePort(String value, String label) {
        int result = parsePortSilently(value, -1);
        if (result < 1) {
            showError(label + " must be between 1 and 65535.");
        }
        return result;
    }

    private int parsePortSilently(String value, int fallback) {
        try {
            int port = Integer.parseInt(value.trim());
            return port >= 1 && port <= 65535 ? port : fallback;
        } catch (NumberFormatException ignored) {
            return fallback;
        }
    }

    private void showError(String message) {
        statusText.setText(message);
        Toast.makeText(this, message, Toast.LENGTH_LONG).show();
    }

    private String readable(Throwable error) {
        String message = error.getMessage();
        return message == null || message.trim().isEmpty()
                ? error.getClass().getSimpleName() : message;
    }

    @Override
    protected void onDestroy() {
        mainHandler.removeCallbacksAndMessages(null);
        receiver.close();
        decodeExecutor.shutdownNow();
        releaseWifiLock();
        phoneRecognizer.close();
        relay.close();
        DecodedFrame pending = pendingFrame.getAndSet(null);
        if (pending != null && !pending.bitmap.isRecycled()) {
            pending.bitmap.recycle();
        }
        if (displayedBitmap != null && !displayedBitmap.isRecycled()) {
            displayedBitmap.recycle();
        }
        logger.close();
        super.onDestroy();
    }

    private TextView text(String value, int sizeSp, int color) {
        TextView view = new TextView(this);
        view.setText(value);
        view.setTextSize(sizeSp);
        view.setTextColor(color);
        view.setPadding(dp(4), dp(3), dp(4), dp(3));
        return view;
    }

    private EditText input(String value, String hint) {
        EditText view = new EditText(this);
        view.setText(value);
        view.setHint(hint);
        view.setSingleLine(true);
        view.setTextColor(Color.WHITE);
        view.setHintTextColor(Color.GRAY);
        return view;
    }

    private LinearLayout.LayoutParams matchWrap() {
        return new LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT,
                LinearLayout.LayoutParams.WRAP_CONTENT);
    }

    private int dp(int value) {
        return Math.round(value * getResources().getDisplayMetrics().density);
    }
}

