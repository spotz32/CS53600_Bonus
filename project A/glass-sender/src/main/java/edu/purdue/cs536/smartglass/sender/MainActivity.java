package edu.purdue.cs536.smartglass.sender;

import android.Manifest;
import android.annotation.SuppressLint;
import android.app.Activity;
import android.content.Intent;
import android.content.SharedPreferences;
import android.content.pm.PackageManager;
import android.graphics.Color;
import android.graphics.ImageFormat;
import android.hardware.Camera;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.os.SystemClock;
import android.text.InputType;
import android.view.Gravity;
import android.view.KeyEvent;
import android.view.MotionEvent;
import android.view.SurfaceHolder;
import android.view.SurfaceView;
import android.view.View;
import android.view.WindowManager;
import android.widget.Button;
import android.widget.EditText;
import android.widget.FrameLayout;
import android.widget.LinearLayout;
import android.widget.TextView;
import android.widget.Toast;

import edu.purdue.cs536.smartglass.protocol.StreamProtocol;
import edu.purdue.cs536.smartglass.protocol.TapSequence;
import org.json.JSONObject;

import java.io.BufferedOutputStream;
import java.io.DataOutputStream;
import java.io.IOException;
import java.net.InetSocketAddress;
import java.net.Socket;
import java.net.HttpURLConnection;
import java.net.URL;
import java.io.BufferedReader;
import java.io.InputStreamReader;
import java.util.ArrayList;
import java.util.Comparator;
import java.util.List;
import java.util.Locale;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.atomic.AtomicBoolean;
import java.util.concurrent.atomic.AtomicInteger;
import java.util.concurrent.atomic.AtomicLong;

/** Captures Air 2 camera ID 0 and sends JPEG frames to the phone over TCP. */
@SuppressLint("SetTextI18n") // This technical prototype intentionally displays live numeric state.
@SuppressWarnings("deprecation") // INMO's Air 2 documentation explicitly uses Camera.open(0).
public final class MainActivity extends Activity implements SurfaceHolder.Callback {
    private static final int CAMERA_PERMISSION_REQUEST = 100;
    private static final int CAMERA_ID = 0;
    private static final int TARGET_WIDTH = 640;
    private static final int TARGET_HEIGHT = 480;
    private static final long SEND_STALL_TIMEOUT_MS = 5_000;
    private static final long MAX_RECONNECT_DELAY_MS = 15_000;

    private final Handler mainHandler = new Handler(Looper.getMainLooper());
    private final ExecutorService connectionExecutor = Executors.newSingleThreadExecutor();
    private final ExecutorService frameExecutor = Executors.newSingleThreadExecutor();
    private final AtomicBoolean frameBusy = new AtomicBoolean(false);
    private final AtomicInteger connectionGeneration = new AtomicInteger();
    private final AtomicLong sentFrames = new AtomicLong();
    private final AtomicLong sentBytes = new AtomicLong();
    private final AtomicLong droppedFrames = new AtomicLong();
    private final AtomicLong throttledFrames = new AtomicLong();
    private final AtomicBoolean reconnectScheduled = new AtomicBoolean(false);
    private final Object connectionLock = new Object();
    private final AdaptiveQualityController qualityController =
            new AdaptiveQualityController();

    private SurfaceView preview;
    private EditText hostInput;
    private EditText portInput;
    private EditText rotationInput;
    private Button startButton;
    private Button stopButton;
    private Button statsButton;
    private TextView statusText;
    private TextView statsText;
    private LinearLayout controlsPanel;
    private View privacyCover;

    private Camera camera;
    private int previewWidth;
    private int previewHeight;
    private volatile boolean streaming;
    private volatile Socket socket;
    private volatile DataOutputStream output;
    private volatile long sessionStartedMs;
    private volatile long stoppedElapsedMs;
    private volatile long lastFrameSubmittedMs;
    private volatile long lastFrameSentMs;
    private volatile long lastSendTimeMs;
    private volatile int activeRotation;
    private volatile boolean pendingAutoStart;
    private volatile boolean desiredStreaming;
    private volatile String activeHost = "";
    private volatile int activePort;
    private volatile int reconnectAttempt;
    private SessionLogger logger;
    private SharedPreferences preferences;
    private int recognitionRelayPort = 8081;
    private final ExecutorService recognitionExecutor = Executors.newSingleThreadExecutor();
    private final AtomicBoolean recognitionRequestBusy = new AtomicBoolean();
    private final TapSequence keyTaps = new TapSequence();
    private final TapSequence screenTaps = new TapSequence();
    private float touchStartX;
    private float touchStartY;
    private boolean touchMoved;
    private final List<KeyEvent> pendingTapKeys = new ArrayList<>();
    private final Runnable flushTapKeys = () -> {
        List<KeyEvent> events = new ArrayList<>(pendingTapKeys);
        pendingTapKeys.clear();
        for (KeyEvent event : events) { MainActivity.super.dispatchKeyEvent(event); }
    };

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
        logger = new SessionLogger(this);
        preferences = getSharedPreferences("sender", MODE_PRIVATE);
        buildInterface();
        applyIntentConfiguration(getIntent());
        preview.getHolder().addCallback(this);
        requestCameraIfNeeded();
        mainHandler.post(statsUpdater);
        logger.log("APP_STARTED", -1, 0, "log=" + logger.path());
    }

    private void buildInterface() {
        LinearLayout root = new LinearLayout(this);
        root.setOrientation(LinearLayout.VERTICAL);
        root.setBackgroundColor(Color.rgb(13, 20, 32));

        preview = new SurfaceView(this);
        preview.setKeepScreenOn(true);
        FrameLayout previewContainer = new FrameLayout(this);
        previewContainer.addView(preview, new FrameLayout.LayoutParams(
                FrameLayout.LayoutParams.MATCH_PARENT,
                FrameLayout.LayoutParams.MATCH_PARENT));

        privacyCover = new View(this);
        privacyCover.setBackgroundColor(Color.BLACK);
        privacyCover.setContentDescription("Livestream hidden. Tap to restore the view.");
        privacyCover.setVisibility(View.GONE);
        privacyCover.setOnClickListener(view -> restoreView());
        previewContainer.addView(privacyCover, new FrameLayout.LayoutParams(
                FrameLayout.LayoutParams.MATCH_PARENT,
                FrameLayout.LayoutParams.MATCH_PARENT));

        root.addView(previewContainer, new LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT, 0, 1f));

        LinearLayout controls = new LinearLayout(this);
        controlsPanel = controls;
        controls.setOrientation(LinearLayout.VERTICAL);
        controls.setPadding(dp(12), dp(8), dp(12), dp(8));

        TextView title = text(getString(R.string.sender_title), 20, Color.WHITE);
        title.setGravity(Gravity.CENTER);
        controls.addView(title, matchWrap());

        LinearLayout addressRow = new LinearLayout(this);
        addressRow.setOrientation(LinearLayout.HORIZONTAL);
        hostInput = input(
                preferences.getString("host", ""),
                getString(R.string.phone_host_hint));
        portInput = input(
                Integer.toString(preferences.getInt("port", 5000)),
                getString(R.string.port_hint));
        portInput.setInputType(InputType.TYPE_CLASS_NUMBER);
        addressRow.addView(hostInput, new LinearLayout.LayoutParams(0, dp(48), 3f));
        addressRow.addView(portInput, new LinearLayout.LayoutParams(0, dp(48), 1f));
        controls.addView(addressRow, matchWrap());

        rotationInput = input(
                Integer.toString(preferences.getInt("rotation", 0)),
                getString(R.string.rotation_hint));
        rotationInput.setInputType(InputType.TYPE_CLASS_NUMBER);
        controls.addView(rotationInput, new LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT, dp(48)));

        LinearLayout buttonRow = new LinearLayout(this);
        buttonRow.setOrientation(LinearLayout.HORIZONTAL);
        startButton = new Button(this);
        startButton.setText(R.string.start_stream);
        startButton.setEnabled(false);
        startButton.setOnClickListener(view -> startStreaming());
        stopButton = new Button(this);
        stopButton.setText(R.string.stop_stream);
        stopButton.setEnabled(false);
        stopButton.setOnClickListener(view -> stopStreaming("Stopped by user"));
        buttonRow.addView(startButton, new LinearLayout.LayoutParams(0, dp(48), 1f));
        buttonRow.addView(stopButton, new LinearLayout.LayoutParams(0, dp(48), 1f));
        controls.addView(buttonRow, matchWrap());

        statusText = text(getString(R.string.camera_waiting), 15, Color.rgb(122, 231, 199));
        statsButton = new Button(this);
        statsButton.setText("Show stats");
        Button minimizeButton = new Button(this);
        minimizeButton.setText("Hide entire view");
        minimizeButton.setOnClickListener(view -> minimizeView());
        statsText = text(
                "Elapsed: 00:00 | Network: GOOD Q70 10 FPS | Frames: 0 | 0.00 Mbps",
                13, Color.LTGRAY);
        statsText.setVisibility(View.GONE);
        statsButton.setOnClickListener(view -> toggleStats());
        controls.addView(statusText, matchWrap());
        LinearLayout viewButtons = new LinearLayout(this);
        viewButtons.setOrientation(LinearLayout.HORIZONTAL);
        viewButtons.addView(statsButton, new LinearLayout.LayoutParams(0, dp(42), 1f));
        viewButtons.addView(minimizeButton, new LinearLayout.LayoutParams(0, dp(42), 1f));
        controls.addView(viewButtons, matchWrap());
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

    private void minimizeView() {
        controlsPanel.setVisibility(View.GONE);
        privacyCover.setVisibility(View.VISIBLE);
        privacyCover.bringToFront();
        getWindow().getDecorView().setSystemUiVisibility(
                View.SYSTEM_UI_FLAG_IMMERSIVE_STICKY
                        | View.SYSTEM_UI_FLAG_FULLSCREEN
                        | View.SYSTEM_UI_FLAG_HIDE_NAVIGATION
                        | View.SYSTEM_UI_FLAG_LAYOUT_FULLSCREEN
                        | View.SYSTEM_UI_FLAG_LAYOUT_HIDE_NAVIGATION
                        | View.SYSTEM_UI_FLAG_LAYOUT_STABLE);
    }

    private void restoreView() {
        privacyCover.setVisibility(View.GONE);
        controlsPanel.setVisibility(View.VISIBLE);
        getWindow().getDecorView().setSystemUiVisibility(View.SYSTEM_UI_FLAG_VISIBLE);
    }

    private void applyIntentConfiguration(Intent intent) {
        if (intent == null) {
            return;
        }
        String host = intent.getStringExtra("host");
        int port = intent.getIntExtra("port", -1);
        int rotation = intent.getIntExtra("rotation", -1);
        if (host != null && !host.trim().isEmpty()) {
            hostInput.setText(host.trim());
        }
        if (port > 0) {
            portInput.setText(Integer.toString(port));
        }
        if (isValidRotation(rotation)) {
            rotationInput.setText(Integer.toString(rotation));
        }
        pendingAutoStart = intent.getBooleanExtra("auto_start", false);
        recognitionRelayPort = intent.getIntExtra("relay_port", 8081);
    }

    @Override
    @SuppressLint("GestureBackNavigation") // Air2 Android 9 emits hardware BACK for touchpad double taps.
    public boolean dispatchKeyEvent(KeyEvent event) {
        int code = event.getKeyCode();
        if (code == KeyEvent.KEYCODE_ENTER || code == KeyEvent.KEYCODE_DPAD_CENTER
                || code == KeyEvent.KEYCODE_BACK) {
            if (event.getRepeatCount() > 0) { return true; }
            pendingTapKeys.add(new KeyEvent(event));
            mainHandler.removeCallbacks(flushTapKeys);
            if (event.getAction() == KeyEvent.ACTION_UP) {
                logger.log("TOUCH_KEY", -1, 0, "keycode=" + code);
                if (keyTaps.add(SystemClock.elapsedRealtime(), code == KeyEvent.KEYCODE_BACK ? 2 : 1)) {
                    pendingTapKeys.clear();
                    toggleRecognition();
                } else {
                    mainHandler.postDelayed(flushTapKeys, TapSequence.MAX_GAP_MS);
                }
            }
            return true;
        }
        return super.dispatchKeyEvent(event);
    }

    @Override
    public boolean dispatchTouchEvent(MotionEvent event) {
        // Observe direct screen/trackpad touches too; leave ordinary UI dispatch intact.
        if (event.getActionMasked() == MotionEvent.ACTION_DOWN) {
            touchStartX = event.getX();
            touchStartY = event.getY();
            touchMoved = false;
        } else if (Math.abs(event.getX() - touchStartX) > dp(24)
                || Math.abs(event.getY() - touchStartY) > dp(24)
                || event.getPointerCount() > 1) {
            touchMoved = true;
        }
        if (event.getActionMasked() == MotionEvent.ACTION_UP
                && !touchMoved
                && event.getEventTime() - event.getDownTime() < 250) {
            if (screenTaps.add(SystemClock.elapsedRealtime(), 1)) { toggleRecognition(); }
        }
        return super.dispatchTouchEvent(event);
    }

    private void toggleRecognition() {
        String phoneHost = hostInput.getText().toString().trim();
        if (phoneHost.isEmpty() || !recognitionRequestBusy.compareAndSet(false, true)) { return; }
        recognitionExecutor.execute(() -> {
            HttpURLConnection connection = null;
            try {
                connection = (HttpURLConnection) new URL("http://" + phoneHost + ":"
                        + recognitionRelayPort + "/recognition/toggle").openConnection();
                connection.setConnectTimeout(3000);
                connection.setReadTimeout(3000);
                connection.setRequestMethod("POST");
                StringBuilder body = new StringBuilder();
                try (BufferedReader reader = new BufferedReader(new InputStreamReader(connection.getInputStream()))) {
                    String line;
                    while ((line = reader.readLine()) != null) { body.append(line); }
                }
                boolean enabled = new JSONObject(body.toString()).getBoolean("enabled");
                logger.log("RECOGNITION_TOGGLED", -1, 0, "enabled=" + enabled);
                runOnUiThread(() -> Toast.makeText(this,
                        "Gesture recognition " + (enabled ? "on" : "off"), Toast.LENGTH_SHORT).show());
            } catch (Exception error) {
                logger.log("RECOGNITION_CONTROL_ERROR", -1, 0, readable(error));
                runOnUiThread(() -> Toast.makeText(this,
                        "Cannot reach phone recognition control", Toast.LENGTH_LONG).show());
            } finally {
                if (connection != null) { connection.disconnect(); }
                recognitionRequestBusy.set(false);
            }
        });
    }

    private void requestCameraIfNeeded() {
        if (checkSelfPermission(Manifest.permission.CAMERA) == PackageManager.PERMISSION_GRANTED) {
            maybeOpenCamera();
        } else {
            requestPermissions(new String[]{Manifest.permission.CAMERA}, CAMERA_PERMISSION_REQUEST);
        }
    }

    @Override
    public void onRequestPermissionsResult(
            int requestCode,
            String[] permissions,
            int[] grantResults
    ) {
        super.onRequestPermissionsResult(requestCode, permissions, grantResults);
        if (requestCode != CAMERA_PERMISSION_REQUEST) {
            return;
        }
        if (grantResults.length > 0 && grantResults[0] == PackageManager.PERMISSION_GRANTED) {
            maybeOpenCamera();
        } else {
            showError("Camera permission is required to stream the Air 2 view.");
        }
    }

    @Override
    public void surfaceCreated(SurfaceHolder holder) {
        maybeOpenCamera();
    }

    @Override
    public void surfaceChanged(SurfaceHolder holder, int format, int width, int height) {
        // The camera chooses a supported preview size when it opens.
    }

    @Override
    public void surfaceDestroyed(SurfaceHolder holder) {
        stopStreaming("Preview surface closed");
        releaseCamera();
    }

    private synchronized void maybeOpenCamera() {
        if (camera != null
                || checkSelfPermission(Manifest.permission.CAMERA) != PackageManager.PERMISSION_GRANTED
                || !preview.getHolder().getSurface().isValid()) {
            return;
        }
        try {
            Camera opened = Camera.open(CAMERA_ID);
            camera = opened;
            Camera.Parameters parameters = opened.getParameters();
            Camera.Size selectedSize = choosePreviewSize(parameters.getSupportedPreviewSizes());
            parameters.setPreviewSize(selectedSize.width, selectedSize.height);
            parameters.setPreviewFormat(ImageFormat.NV21);
            List<String> focusModes = parameters.getSupportedFocusModes();
            if (focusModes != null
                    && focusModes.contains(Camera.Parameters.FOCUS_MODE_CONTINUOUS_VIDEO)) {
                parameters.setFocusMode(Camera.Parameters.FOCUS_MODE_CONTINUOUS_VIDEO);
            }
            opened.setParameters(parameters);
            opened.setPreviewDisplay(preview.getHolder());
            previewWidth = selectedSize.width;
            previewHeight = selectedSize.height;
            int bytesPerBuffer = previewWidth * previewHeight
                    * ImageFormat.getBitsPerPixel(ImageFormat.NV21) / 8;
            for (int index = 0; index < 3; index++) {
                opened.addCallbackBuffer(new byte[bytesPerBuffer]);
            }
            opened.setPreviewCallbackWithBuffer(this::onPreviewFrame);
            opened.startPreview();
            statusText.setText(String.format(Locale.US,
                    "Camera %d ready: %dx%d", CAMERA_ID, previewWidth, previewHeight));
            startButton.setEnabled(true);
            logger.log("CAMERA_READY", -1, 0,
                    previewWidth + "x" + previewHeight + "; cameraId=" + CAMERA_ID);
            if (pendingAutoStart) {
                pendingAutoStart = false;
                startStreaming();
            }
        } catch (Exception error) {
            releaseCamera();
            showError("Could not open Air 2 camera ID 0: " + readable(error));
            logger.log("CAMERA_ERROR", -1, 0, readable(error));
        }
    }

    private Camera.Size choosePreviewSize(List<Camera.Size> sizes) throws IOException {
        if (sizes == null || sizes.isEmpty()) {
            throw new IOException("Camera reported no preview sizes.");
        }
        return sizes.stream()
                .min(Comparator.comparingInt(size ->
                        Math.abs(size.width - TARGET_WIDTH)
                                + Math.abs(size.height - TARGET_HEIGHT)))
                .orElse(sizes.get(0));
    }

    private void onPreviewFrame(byte[] data, Camera source) {
        if (data == null) {
            return;
        }
        if (!streaming) {
            returnCameraBuffer(source, data);
            return;
        }
        AdaptiveQualityController.Tier tier = qualityController.tier();
        long nowMs = SystemClock.elapsedRealtime();
        if (nowMs - lastFrameSubmittedMs < tier.frameIntervalMs()) {
            throttledFrames.incrementAndGet();
            returnCameraBuffer(source, data);
            return;
        }
        if (!frameBusy.compareAndSet(false, true)) {
            droppedFrames.incrementAndGet();
            returnCameraBuffer(source, data);
            return;
        }
        lastFrameSubmittedMs = nowMs;

        final long captureTimeMs = System.currentTimeMillis();
        final int width = previewWidth;
        final int height = previewHeight;
        final int rotation = activeRotation;
        final AdaptiveQualityController.Tier frameTier = tier;
        frameExecutor.execute(() -> {
            try {
                long encodeStartedMs = SystemClock.elapsedRealtime();
                byte[] jpeg = JpegEncoder.encode(
                        data,
                        width,
                        height,
                        frameTier.jpegQuality,
                        rotation,
                        frameTier.scaleDivisor);
                long encodeTimeMs = SystemClock.elapsedRealtime() - encodeStartedMs;
                long frameId = sentFrames.get() + 1;
                DataOutputStream activeOutput = output;
                if (!streaming || activeOutput == null) {
                    return;
                }
                int scaledWidth = Math.max(1, width / frameTier.scaleDivisor);
                int scaledHeight = Math.max(1, height / frameTier.scaleDivisor);
                int outputWidth = rotation % 180 == 0 ? scaledWidth : scaledHeight;
                int outputHeight = rotation % 180 == 0 ? scaledHeight : scaledWidth;
                if (!streaming || output != activeOutput) {
                    return;
                }
                long sendStartedMs = SystemClock.elapsedRealtime();
                StreamProtocol.writeFrame(
                        activeOutput,
                        frameId,
                        captureTimeMs,
                        outputWidth,
                        outputHeight,
                        rotation,
                        frameTier.protocolValue(),
                        frameTier.jpegQuality,
                        frameTier.targetFps,
                        (int) Math.min(Integer.MAX_VALUE, lastSendTimeMs),
                        jpeg);
                long sendTimeMs = SystemClock.elapsedRealtime() - sendStartedMs;
                lastSendTimeMs = sendTimeMs;
                lastFrameSentMs = SystemClock.elapsedRealtime();
                sentFrames.incrementAndGet();
                sentBytes.addAndGet(jpeg.length);
                AdaptiveQualityController.Tier nextTier = qualityController.recordFrame(
                        sendTimeMs,
                        encodeTimeMs + sendTimeMs,
                        lastFrameSentMs);
                if (nextTier != frameTier) {
                    logger.log("QUALITY_CHANGED", frameId, jpeg.length,
                            frameTier.label + "->" + nextTier.label
                                    + ";send_ms=" + sendTimeMs
                                    + ";total_ms=" + (encodeTimeMs + sendTimeMs));
                }
                logger.log("FRAME_SENT", frameId, jpeg.length,
                        "encode_ms=" + encodeTimeMs
                                + ";send_ms=" + sendTimeMs
                                + ";tier=" + frameTier.label
                                + ";quality=" + frameTier.jpegQuality
                                + ";target_fps=" + frameTier.targetFps
                                + ";size=" + outputWidth + "x" + outputHeight);
            } catch (Exception error) {
                logger.log("STREAM_ERROR", sentFrames.get(), 0, readable(error));
                handleNetworkFailure("Stream failed: " + readable(error));
            } finally {
                frameBusy.set(false);
                returnCameraBuffer(source, data);
            }
        });
    }

    private void returnCameraBuffer(Camera source, byte[] data) {
        try {
            source.addCallbackBuffer(data);
        } catch (RuntimeException ignored) {
            // Camera may have been released while the encoder finished a frame.
        }
    }

    private void startStreaming() {
        if (desiredStreaming || streaming || camera == null) {
            return;
        }
        String host = hostInput.getText().toString().trim();
        if (host.isEmpty()) {
            host = preferences.getString("host", "").trim();
            if (!host.isEmpty()) {
                hostInput.setText(host);
            }
        }
        int port = parsePort(portInput.getText().toString());
        int rotation = parseRotation(true);
        if (host.isEmpty()) {
            showError("Enter the phone IP address. The last successful value is reused by default.");
            return;
        }
        if (port < 1 || rotation < 0) {
            return;
        }
        preferences.edit()
                .putString("host", host)
                .putInt("port", port)
                .putInt("rotation", rotation)
                .apply();
        activeRotation = rotation;
        activeHost = host;
        activePort = port;
        desiredStreaming = true;
        reconnectAttempt = 0;
        reconnectScheduled.set(false);
        qualityController.reset();
        sentFrames.set(0);
        sentBytes.set(0);
        droppedFrames.set(0);
        throttledFrames.set(0);
        lastFrameSubmittedMs = 0;
        lastSendTimeMs = 0;
        sessionStartedMs = SystemClock.elapsedRealtime();
        stoppedElapsedMs = 0;
        lastFrameSentMs = sessionStartedMs;

        int generation = connectionGeneration.incrementAndGet();
        startButton.setEnabled(false);
        stopButton.setEnabled(true);
        statusText.setText("Connecting to " + host + ":" + port + "…");
        logger.log("CONNECTING", -1, 0, host + ":" + port);
        final String targetHost = host;
        final int targetPort = port;
        connectionExecutor.execute(() -> connect(targetHost, targetPort, generation));
    }

    private void connect(String host, int port, int generation) {
        Socket candidate = new Socket();
        try {
            candidate.connect(new InetSocketAddress(host, port), 5000);
            candidate.setTcpNoDelay(true);
            candidate.setKeepAlive(true);
            candidate.setSendBufferSize(64 * 1024);
            DataOutputStream candidateOutput = new DataOutputStream(
                    new BufferedOutputStream(candidate.getOutputStream(), 128 * 1024));
            StreamProtocol.writePreamble(candidateOutput);
            if (generation != connectionGeneration.get()) {
                candidate.close();
                return;
            }
            synchronized (connectionLock) {
                closeQuietly(output);
                closeQuietly(socket);
                socket = candidate;
                output = candidateOutput;
                streaming = true;
            }
            reconnectAttempt = 0;
            reconnectScheduled.set(false);
            lastFrameSentMs = SystemClock.elapsedRealtime();
            logger.log("CONNECTED", -1, 0, host + ":" + port);
            runOnUiThread(() -> statusText.setText(
                    "Streaming to " + host + ":" + port
                            + " | Adaptive " + qualityController.tier().label));
        } catch (Exception error) {
            try {
                candidate.close();
            } catch (IOException ignored) {
            }
            if (generation == connectionGeneration.get()) {
                logger.log("CONNECT_ERROR", -1, 0, readable(error));
                scheduleReconnect("Connection failed: " + readable(error), generation);
            }
        }
    }

    private void stopStreaming(String reason) {
        if (desiredStreaming && sessionStartedMs > 0) {
            stoppedElapsedMs = Math.max(
                    0, SystemClock.elapsedRealtime() - sessionStartedMs);
        }
        desiredStreaming = false;
        connectionGeneration.incrementAndGet();
        reconnectScheduled.set(false);
        boolean wasActive = streaming || socket != null;
        streaming = false;
        closeActiveConnection();
        if (wasActive) {
            logger.log("STREAM_STOPPED", sentFrames.get(), sentBytes.get(), reason);
        }
        runOnUiThread(() -> {
            statusText.setText(reason);
            startButton.setEnabled(camera != null);
            stopButton.setEnabled(false);
        });
    }

    private void handleNetworkFailure(String reason) {
        if (!desiredStreaming) {
            return;
        }
        streaming = false;
        qualityController.recordNetworkFailure(SystemClock.elapsedRealtime());
        closeActiveConnection();
        int generation = connectionGeneration.get();
        logger.log("NETWORK_FAILURE", sentFrames.get(), sentBytes.get(), reason);
        scheduleReconnect(reason, generation);
    }

    private void scheduleReconnect(String reason, int generation) {
        if (!desiredStreaming || generation != connectionGeneration.get()) {
            return;
        }
        if (!reconnectScheduled.compareAndSet(false, true)) {
            return;
        }
        int attempt = reconnectAttempt++;
        long delayMs = Math.min(
                MAX_RECONNECT_DELAY_MS,
                1_000L << Math.min(attempt, 4));
        runOnUiThread(() -> statusText.setText(String.format(Locale.US,
                "%s | reconnecting in %.1f s (attempt %d)",
                reason, delayMs / 1000.0, attempt + 1)));
        logger.log("RECONNECT_SCHEDULED", sentFrames.get(), 0,
                "attempt=" + (attempt + 1) + ";delay_ms=" + delayMs);
        mainHandler.postDelayed(() -> {
            reconnectScheduled.set(false);
            if (!desiredStreaming || generation != connectionGeneration.get()) {
                return;
            }
            statusText.setText("Reconnecting to " + activeHost + ":" + activePort + "…");
            connectionExecutor.execute(() -> connect(activeHost, activePort, generation));
        }, delayMs);
    }

    private void closeActiveConnection() {
        synchronized (connectionLock) {
            closeQuietly(output);
            closeQuietly(socket);
            output = null;
            socket = null;
        }
    }

    private void updateStats() {
        long nowMs = SystemClock.elapsedRealtime();
        if (desiredStreaming
                && streaming
                && lastFrameSentMs > 0
                && nowMs - lastFrameSentMs > SEND_STALL_TIMEOUT_MS) {
            handleNetworkFailure("No frame sent for 5 seconds");
        }
        long frames = sentFrames.get();
        long bytes = sentBytes.get();
        long elapsedMs = sessionStartedMs == 0
                ? 0
                : desiredStreaming
                ? Math.max(1, nowMs - sessionStartedMs)
                : stoppedElapsedMs;
        double fps = elapsedMs == 0 ? 0 : frames * 1000.0 / elapsedMs;
        double mbps = elapsedMs == 0 ? 0 : bytes * 8.0 / elapsedMs / 1000.0;
        AdaptiveQualityController.Tier tier = qualityController.tier();
        statsText.setText(String.format(Locale.US,
                "Elapsed: %s | Network: %s Q%d %d FPS | send %.0f ms"
                        + " | Frames: %d | Busy drops: %d | Throttled: %d | %.1f FPS | %.2f Mbps",
                formatElapsed(elapsedMs), tier.label, tier.jpegQuality, tier.targetFps,
                qualityController.averageSendMs(), frames, droppedFrames.get(),
                throttledFrames.get(), fps, mbps));
        if (streaming) {
            statusText.setText("Streaming to " + activeHost + ":" + activePort
                    + " | Adaptive " + tier.label);
        }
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

    private int parsePort(String value) {
        try {
            int port = Integer.parseInt(value.trim());
            if (port >= 1 && port <= 65535) {
                return port;
            }
        } catch (NumberFormatException ignored) {
        }
        showError("Port must be between 1 and 65535.");
        return -1;
    }

    private int parseRotation(boolean showMessage) {
        try {
            int rotation = Integer.parseInt(rotationInput.getText().toString().trim());
            if (isValidRotation(rotation)) {
                return rotation;
            }
        } catch (NumberFormatException ignored) {
        }
        if (showMessage) {
            showError("Rotation must be 0, 90, 180, or 270.");
        }
        return -1;
    }

    private boolean isValidRotation(int rotation) {
        return rotation == 0 || rotation == 90 || rotation == 180 || rotation == 270;
    }

    private synchronized void releaseCamera() {
        Camera active = camera;
        camera = null;
        if (active != null) {
            try {
                active.setPreviewCallbackWithBuffer(null);
                active.stopPreview();
            } catch (RuntimeException ignored) {
            }
            active.release();
            logger.log("CAMERA_RELEASED", -1, 0, "");
        }
        if (startButton != null) {
            startButton.setEnabled(false);
        }
    }

    @Override
    protected void onResume() {
        super.onResume();
        if (preview != null) {
            maybeOpenCamera();
        }
    }

    @Override
    protected void onPause() {
        stopStreaming("Application paused");
        releaseCamera();
        super.onPause();
    }

    @Override
    protected void onDestroy() {
        mainHandler.removeCallbacksAndMessages(null);
        stopStreaming("Application closed");
        releaseCamera();
        connectionExecutor.shutdownNow();
        frameExecutor.shutdownNow();
        recognitionExecutor.shutdownNow();
        logger.close();
        super.onDestroy();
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

    private void closeQuietly(AutoCloseable closeable) {
        if (closeable == null) {
            return;
        }
        try {
            closeable.close();
        } catch (Exception ignored) {
        }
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

