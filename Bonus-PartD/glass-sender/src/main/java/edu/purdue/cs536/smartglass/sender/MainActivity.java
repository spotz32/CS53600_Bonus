package edu.purdue.cs536.smartglass.sender;

import android.Manifest;
import android.annotation.SuppressLint;
import android.app.Activity;
import android.content.Intent;
import android.content.SharedPreferences;
import android.content.pm.PackageManager;
import android.graphics.Color;
import android.graphics.ImageFormat;
import android.content.res.ColorStateList;
import android.graphics.drawable.GradientDrawable;
import android.graphics.drawable.StateListDrawable;
import android.graphics.Typeface;
import android.hardware.Camera;
import android.net.ConnectivityManager;
import android.net.Network;
import android.net.wifi.WifiManager;
import android.os.Build;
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

import edu.purdue.cs536.smartglass.link.LinkController;
import edu.purdue.cs536.smartglass.protocol.StreamProtocol;
import edu.purdue.cs536.smartglass.protocol.TapSequence;
import org.json.JSONObject;

import java.io.BufferedInputStream;
import java.io.BufferedOutputStream;
import java.io.DataInputStream;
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
import java.util.concurrent.ScheduledExecutorService;
import java.util.concurrent.ScheduledFuture;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicBoolean;
import java.util.concurrent.atomic.AtomicInteger;
import java.util.concurrent.atomic.AtomicLong;
import java.util.concurrent.atomic.AtomicReference;
import java.util.concurrent.locks.ReentrantLock;

/**
 * Captures Air 2 camera ID 0 and sends JPEG frames to the phone over TCP (Part D, protocol v3).
 *
 * <p>Networking differs from Part A in the ways the Part C traces called for: the phone
 * acknowledges every record and {@link LinkController} uses those ACKs for pacing, an
 * in-flight window, adaptation and a 2.5 s liveness bound; a dead connection is closed at the
 * socket (Part A closed the buffered stream, whose flush blocked behind the stuck write and
 * hung the watchdog on the UI thread); reconnects start immediately with 0.75 s connect attempts, a 0.5 s backoff cap, and
 * are expedited by Android network callbacks.
 */
@SuppressLint("SetTextI18n") // This technical prototype intentionally displays live numeric state.
@SuppressWarnings("deprecation") // INMO's Air 2 documentation explicitly uses Camera.open(0).
public final class MainActivity extends Activity implements SurfaceHolder.Callback {
    private static final int CAMERA_PERMISSION_REQUEST = 100;
    private static final int CAMERA_ID = 0;
    private static final int TARGET_WIDTH = 640;
    private static final int TARGET_HEIGHT = 480;
    /**
     * A LAN SYN-ACK takes ~10 ms, so a short timeout lets the next attempt start soon after the
     * phone rejoins Wi-Fi. With a 2 s timeout and a 2 s backoff cap the first Part D field runs
     * reconnected ~1.5-2 s after the phone was back. Every fourth attempt waits longer so a slow
     * but working path (e.g. a congested campus WLAN) can still connect.
     */
    private static final int CONNECT_TIMEOUT_MS = 750;
    private static final int SLOW_CONNECT_TIMEOUT_MS = 2_000;
    /** LAN reconnects are cheap; Part A waited 1, 2, 4, 8 then 15 s between attempts. */
    private static final long[] RECONNECT_DELAYS_MS = {0, 100, 250, 500};
    private static final long LINK_TICK_MS = 100;
    private static final long LINK_STATS_INTERVAL_MS = 1_000;

    /** One TCP connection to the phone; closed only at the socket so it never blocks. */
    private static final class Connection {
        final int generation;
        final Socket socket;
        final DataOutputStream output;
        final ReentrantLock writeLock = new ReentrantLock();
        final AtomicBoolean closed = new AtomicBoolean();

        Connection(int generation, Socket socket, DataOutputStream output) {
            this.generation = generation;
            this.socket = socket;
            this.output = output;
        }

        void closeHard() {
            if (closed.compareAndSet(false, true)) {
                try {
                    socket.close(); // Unblocks a writer stuck in a full TCP send buffer.
                } catch (IOException ignored) {
                }
            }
        }
    }

    private final Handler mainHandler = new Handler(Looper.getMainLooper());
    private final ExecutorService connectionExecutor = Executors.newSingleThreadExecutor();
    private final ExecutorService frameExecutor = Executors.newSingleThreadExecutor();
    private final ExecutorService ackExecutor = Executors.newCachedThreadPool();
    private final ExecutorService heartbeatExecutor = Executors.newSingleThreadExecutor();
    private final ScheduledExecutorService linkScheduler =
            Executors.newSingleThreadScheduledExecutor();
    private final AtomicBoolean frameBusy = new AtomicBoolean(false);
    private final AtomicBoolean heartbeatBusy = new AtomicBoolean(false);
    private final AtomicInteger connectionGeneration = new AtomicInteger();
    private final AtomicLong sentFrames = new AtomicLong();
    private final AtomicLong sentBytes = new AtomicLong();
    private final AtomicLong droppedFrames = new AtomicLong();
    private final AtomicLong throttledFrames = new AtomicLong();
    private final AtomicLong heartbeatIds = new AtomicLong();
    private final AtomicBoolean reconnectPending = new AtomicBoolean(false);
    private final AtomicReference<Connection> current = new AtomicReference<>();
    private final Object reconnectLock = new Object();
    private final LinkController link = new LinkController();
    private ScheduledFuture<?> pendingReconnect;
    private ScheduledFuture<?> linkTicker;
    private ConnectivityManager.NetworkCallback networkCallback;
    private WifiManager.WifiLock wifiLock;
    private String previewFpsRange = "default";
    private volatile boolean reconnectAfterFailure;
    private volatile long lastLinkStatsMs;
    private volatile long statsWindowFrames;
    private volatile long statsWindowStartMs;
    private volatile double currentFps;

    private SurfaceView preview;
    private EditText hostInput;
    private EditText portInput;
    private EditText rotationInput;
    private Button startButton;
    private Button stopButton;
    private Button statsButton;
    /** Explicit on/off control; the only way to turn recognition off from the glasses. */
    private Button recognitionButton;
    /** Last recognition state reported by the phone, or null when unknown. */
    private volatile Boolean recognitionOn;
    private TextView statusText;
    private TextView statsText;
    private LinearLayout controlsPanel;
    private View privacyCover;
    /** Gesture label shown on the black cover while recognition is on. */
    private TextView coverGestureText;
    private static final long COVER_GESTURE_POLL_MS = 300;
    private final ExecutorService coverGestureExecutor = Executors.newSingleThreadExecutor();
    private final AtomicBoolean coverGestureBusy = new AtomicBoolean();
    private final Runnable coverGesturePoller = new Runnable() {
        @Override
        public void run() {
            pollRecognitionStatus();
            mainHandler.postDelayed(this, COVER_GESTURE_POLL_MS);
        }
    };

    private Camera camera;
    private int previewWidth;
    private int previewHeight;
    private volatile long sessionStartedMs;
    private volatile long stoppedElapsedMs;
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
            // Keep the on/off button in sync with the phone (the cover poller covers hidden mode).
            if (privacyCover.getVisibility() != View.VISIBLE) { pollRecognitionStatus(); }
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
        registerNetworkCallback();
        logger.log("APP_STARTED", -1, 0, "log=" + logger.path()
                + ";build=PartD;variant=v2-fast-resume;protocol=" + StreamProtocol.VERSION);
    }

    /**
     * Wi-Fi state changes drive the transport directly: losing the default network fails the
     * connection at once (Part A waited for a write error), and regaining it reconnects
     * immediately instead of waiting out the backoff timer.
     */
    private void registerNetworkCallback() {
        ConnectivityManager connectivity = getSystemService(ConnectivityManager.class);
        if (connectivity == null) {
            return;
        }
        networkCallback = new ConnectivityManager.NetworkCallback() {
            @Override
            public void onAvailable(Network network) {
                logger.log("NETWORK_AVAILABLE", sentFrames.get(), 0, String.valueOf(network));
                expediteReconnect();
            }

            @Override
            public void onLost(Network network) {
                logger.log("NETWORK_LOST", sentFrames.get(), 0, String.valueOf(network));
                Connection active = current.get();
                if (active != null) {
                    failConnection(active, "Wi-Fi network lost");
                }
            }
        };
        try {
            connectivity.registerDefaultNetworkCallback(networkCallback);
        } catch (RuntimeException error) {
            networkCallback = null;
            logger.log("NETWORK_CALLBACK_ERROR", -1, 0, readable(error));
        }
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

        FrameLayout cover = new FrameLayout(this);
        privacyCover = cover;
        privacyCover.setBackgroundColor(Color.BLACK);
        privacyCover.setContentDescription("Livestream hidden. Tap to restore the view.");
        privacyCover.setVisibility(View.GONE);
        privacyCover.setOnClickListener(view -> restoreView());
        coverGestureText = text("", 40, Color.rgb(122, 231, 199));
        coverGestureText.setGravity(Gravity.CENTER);
        coverGestureText.setTypeface(Typeface.DEFAULT_BOLD);
        coverGestureText.setVisibility(View.GONE);
        cover.addView(coverGestureText, new FrameLayout.LayoutParams(
                FrameLayout.LayoutParams.MATCH_PARENT,
                FrameLayout.LayoutParams.WRAP_CONTENT, Gravity.CENTER));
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
        buttonRow.addView(startButton, buttonParams(48));
        buttonRow.addView(stopButton, buttonParams(48));
        controls.addView(buttonRow, matchWrap());

        recognitionButton = new Button(this);
        recognitionButton.setText("Gesture recognition: ?");
        recognitionButton.setOnClickListener(view ->
                setRecognition(!Boolean.TRUE.equals(recognitionOn), true));
        LinearLayout.LayoutParams recognitionParams = new LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT, dp(48));
        recognitionParams.setMargins(dp(4), dp(4), dp(4), dp(4));
        controls.addView(recognitionButton, recognitionParams);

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
        viewButtons.addView(statsButton, buttonParams(42));
        viewButtons.addView(minimizeButton, buttonParams(42));
        for (Button button : new Button[]{
                startButton, stopButton, recognitionButton, statsButton, minimizeButton}) {
            styleButton(button);
        }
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
        mainHandler.removeCallbacks(coverGesturePoller);
        mainHandler.post(coverGesturePoller);
    }

    private void restoreView() {
        mainHandler.removeCallbacks(coverGesturePoller);
        coverGestureText.setVisibility(View.GONE);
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
                    setRecognition(true, false);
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
            if (screenTaps.add(SystemClock.elapsedRealtime(), 1)) { setRecognition(true, false); }
        }
        return super.dispatchTouchEvent(event);
    }

    /**
     * Reads the phone's recognition state: keeps the on/off button current and, while the view
     * is hidden, shows the current gesture on the black cover. The cover stays plain black when
     * recognition is off or the phone cannot be reached.
     */
    private void pollRecognitionStatus() {
        String phoneHost = hostInput.getText().toString().trim();
        if (phoneHost.isEmpty() || !coverGestureBusy.compareAndSet(false, true)) { return; }
        coverGestureExecutor.execute(() -> {
            String label = null;
            HttpURLConnection connection = null;
            try {
                connection = (HttpURLConnection) new URL("http://" + phoneHost + ":"
                        + recognitionRelayPort + "/recognition").openConnection();
                connection.setConnectTimeout(1000);
                connection.setReadTimeout(1000);
                StringBuilder body = new StringBuilder();
                try (BufferedReader reader = new BufferedReader(new InputStreamReader(connection.getInputStream()))) {
                    String line;
                    while ((line = reader.readLine()) != null) { body.append(line); }
                }
                JSONObject status = new JSONObject(body.toString());
                showRecognitionState(status.optBoolean("enabled", false));
                if (status.optBoolean("enabled", false)) {
                    label = status.optString("label", "");
                }
            } catch (Exception ignored) {
                // Phone unreachable: keep the cover black rather than show a stale gesture.
            } finally {
                if (connection != null) { connection.disconnect(); }
                coverGestureBusy.set(false);
            }
            final String shown = label;
            runOnUiThread(() -> {
                if (privacyCover.getVisibility() != View.VISIBLE) { return; }
                if (shown == null || shown.isEmpty()) {
                    coverGestureText.setVisibility(View.GONE);
                } else {
                    coverGestureText.setText(shown);
                    coverGestureText.setVisibility(View.VISIBLE);
                }
            });
        });
    }

    /**
     * Turns phone recognition on or off. Triple taps on the glasses only ever turn it on
     * ({@code explicit} false), so touching or adjusting the glasses cannot switch it off;
     * turning it off takes the on/off button here or the phone's selector.
     */
    private void setRecognition(boolean enable, boolean explicit) {
        String phoneHost = hostInput.getText().toString().trim();
        if (phoneHost.isEmpty() || !recognitionRequestBusy.compareAndSet(false, true)) { return; }
        final Boolean before = recognitionOn;
        recognitionExecutor.execute(() -> {
            HttpURLConnection connection = null;
            try {
                connection = (HttpURLConnection) new URL("http://" + phoneHost + ":"
                        + recognitionRelayPort
                        + (enable ? "/recognition/on" : "/recognition/off")).openConnection();
                connection.setConnectTimeout(3000);
                connection.setReadTimeout(3000);
                connection.setRequestMethod("POST");
                StringBuilder body = new StringBuilder();
                try (BufferedReader reader = new BufferedReader(new InputStreamReader(connection.getInputStream()))) {
                    String line;
                    while ((line = reader.readLine()) != null) { body.append(line); }
                }
                boolean enabled = new JSONObject(body.toString()).getBoolean("enabled");
                logger.log("RECOGNITION_SET", -1, 0, "enabled=" + enabled
                        + ";source=" + (explicit ? "button" : "taps"));
                showRecognitionState(enabled);
                // Extra taps while it is already on stay quiet instead of toasting every time.
                if (explicit || !Boolean.TRUE.equals(before)) {
                    runOnUiThread(() -> Toast.makeText(this, enabled
                            ? "Gesture recognition on (stays on until you turn it off)"
                            : "Gesture recognition off", Toast.LENGTH_SHORT).show());
                }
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

    private void showRecognitionState(boolean enabled) {
        recognitionOn = enabled;
        runOnUiThread(() -> recognitionButton.setText(enabled
                ? "Gesture recognition: ON (tap to turn off)"
                : "Gesture recognition: OFF (tap to turn on)"));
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
            int[] fpsRange = choosePreviewFpsRange(parameters.getSupportedPreviewFpsRange());
            if (fpsRange != null) {
                parameters.setPreviewFpsRange(fpsRange[0], fpsRange[1]);
                previewFpsRange = (fpsRange[0] / 1000) + "-" + (fpsRange[1] / 1000);
            }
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
                    previewWidth + "x" + previewHeight + "; cameraId=" + CAMERA_ID
                            + "; fps_range=" + previewFpsRange
                            + "; supported_fps=" + describeFpsRanges(
                                    parameters.getSupportedPreviewFpsRange()));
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

    /**
     * Part A never set a preview FPS range, leaving auto-exposure free to slow the camera
     * (commonly to 15 FPS indoors). Prefer the range with the highest maximum, then the
     * highest minimum, so the 30 FPS tier gets 30 camera frames per second.
     */
    private static int[] choosePreviewFpsRange(List<int[]> ranges) {
        if (ranges == null || ranges.isEmpty()) {
            return null;
        }
        int[] best = null;
        for (int[] range : ranges) {
            if (best == null
                    || range[Camera.Parameters.PREVIEW_FPS_MAX_INDEX]
                            > best[Camera.Parameters.PREVIEW_FPS_MAX_INDEX]
                    || (range[Camera.Parameters.PREVIEW_FPS_MAX_INDEX]
                            == best[Camera.Parameters.PREVIEW_FPS_MAX_INDEX]
                    && range[Camera.Parameters.PREVIEW_FPS_MIN_INDEX]
                            > best[Camera.Parameters.PREVIEW_FPS_MIN_INDEX])) {
                best = range;
            }
        }
        return new int[]{best[Camera.Parameters.PREVIEW_FPS_MIN_INDEX],
                best[Camera.Parameters.PREVIEW_FPS_MAX_INDEX]};
    }

    private static String describeFpsRanges(List<int[]> ranges) {
        if (ranges == null) {
            return "unknown";
        }
        StringBuilder text = new StringBuilder();
        for (int[] range : ranges) {
            if (text.length() > 0) {
                text.append(' ');
            }
            text.append(range[0] / 1000).append('-').append(range[1] / 1000);
        }
        return text.toString();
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
        if (!desiredStreaming || current.get() == null) {
            returnCameraBuffer(source, data);
            return;
        }
        if (!frameBusy.compareAndSet(false, true)) {
            droppedFrames.incrementAndGet();
            returnCameraBuffer(source, data);
            return;
        }
        LinkController.Decision decision = link.shouldSendFrame(SystemClock.elapsedRealtime());
        if (decision != LinkController.Decision.SEND) {
            if (decision == LinkController.Decision.PACING_WAIT) {
                throttledFrames.incrementAndGet();
            }
            frameBusy.set(false);
            returnCameraBuffer(source, data);
            return;
        }

        final long captureTimeMs = System.currentTimeMillis();
        final int width = previewWidth;
        final int height = previewHeight;
        final int rotation = activeRotation;
        final LinkController.Tier frameTier = link.tier();
        final Connection connection = current.get();
        frameExecutor.execute(() -> {
            try {
                if (connection == null || connection.closed.get()) {
                    return;
                }
                long encodeStartedMs = SystemClock.elapsedRealtime();
                byte[] jpeg = JpegEncoder.encode(
                        data,
                        width,
                        height,
                        frameTier.jpegQuality,
                        rotation,
                        frameTier.scaleDivisor);
                long encodeTimeMs = SystemClock.elapsedRealtime() - encodeStartedMs;
                link.onEncodeTime(encodeTimeMs);
                long frameId = sentFrames.get() + 1;
                int scaledWidth = Math.max(1, width / frameTier.scaleDivisor);
                int scaledHeight = Math.max(1, height / frameTier.scaleDivisor);
                int outputWidth = rotation % 180 == 0 ? scaledWidth : scaledHeight;
                int outputHeight = rotation % 180 == 0 ? scaledHeight : scaledWidth;
                long sendStartedMs;
                connection.writeLock.lock();
                try {
                    if (connection.closed.get()) {
                        return;
                    }
                    sendStartedMs = SystemClock.elapsedRealtime();
                    // Register before writing: the ACK can arrive before writeFrame returns.
                    link.onFrameSent(frameId, sendStartedMs, System.currentTimeMillis());
                    StreamProtocol.writeFrame(
                            connection.output,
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
                } finally {
                    connection.writeLock.unlock();
                }
                long sendTimeMs = SystemClock.elapsedRealtime() - sendStartedMs;
                lastSendTimeMs = sendTimeMs;
                sentFrames.incrementAndGet();
                sentBytes.addAndGet(jpeg.length);
                logger.log("FRAME_SENT", frameId, jpeg.length,
                        "encode_ms=" + encodeTimeMs
                                + ";send_ms=" + sendTimeMs
                                + ";tier=" + frameTier.label
                                + ";quality=" + frameTier.jpegQuality
                                + ";target_fps=" + frameTier.targetFps
                                + ";size=" + outputWidth + "x" + outputHeight
                                + ";rtt_ewma_ms=" + formatMs(link.rttEwmaMs())
                                + ";inflight=" + link.framesInFlight());
            } catch (Exception error) {
                if (connection != null && !connection.closed.get()) {
                    logger.log("STREAM_ERROR", sentFrames.get(), 0, readable(error));
                    failConnection(connection, "Stream failed: " + readable(error));
                }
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
        if (desiredStreaming || camera == null) {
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
        reconnectAfterFailure = false;
        link.reset();
        sentFrames.set(0);
        sentBytes.set(0);
        droppedFrames.set(0);
        throttledFrames.set(0);
        lastSendTimeMs = 0;
        sessionStartedMs = SystemClock.elapsedRealtime();
        stoppedElapsedMs = 0;
        statsWindowStartMs = sessionStartedMs;
        statsWindowFrames = 0;
        currentFps = 0;

        int generation = connectionGeneration.incrementAndGet();
        startButton.setEnabled(false);
        stopButton.setEnabled(true);
        statusText.setText("Connecting to " + host + ":" + port + "…");
        logger.log("CONNECTING", -1, 0, host + ":" + port);
        acquireWifiLock();
        startLinkTicker();
        final String targetHost = host;
        final int targetPort = port;
        synchronized (reconnectLock) {
            cancelPendingReconnectLocked();
            reconnectPending.set(true);
            connectionExecutor.execute(() -> connect(targetHost, targetPort, generation));
        }
    }

    /** Runs on connectionExecutor; reconnectPending is true for the duration of the attempt. */
    private void connect(String host, int port, int generation) {
        Socket candidate = new Socket();
        boolean connected = false;
        try {
            if (!desiredStreaming || generation != connectionGeneration.get()) {
                return;
            }
            int timeoutMs = reconnectAttempt % 4 == 3 ? SLOW_CONNECT_TIMEOUT_MS : CONNECT_TIMEOUT_MS;
            candidate.connect(new InetSocketAddress(host, port), timeoutMs);
            candidate.setTcpNoDelay(true);
            candidate.setKeepAlive(true);
            candidate.setSendBufferSize(64 * 1024);
            DataOutputStream candidateOutput = new DataOutputStream(
                    new BufferedOutputStream(candidate.getOutputStream(), 32 * 1024));
            DataInputStream ackInput = new DataInputStream(
                    new BufferedInputStream(candidate.getInputStream(), 4 * 1024));
            StreamProtocol.writePreamble(candidateOutput);
            if (!desiredStreaming || generation != connectionGeneration.get()) {
                candidate.close();
                return;
            }
            Connection connection = new Connection(generation, candidate, candidateOutput);
            boolean afterFailure = reconnectAfterFailure;
            link.onConnected(SystemClock.elapsedRealtime(), afterFailure);
            Connection previous = current.getAndSet(connection);
            if (previous != null) {
                previous.closeHard();
            }
            connected = true;
            reconnectAttempt = 0;
            reconnectAfterFailure = false;
            reconnectPending.set(false);
            ackExecutor.execute(() -> readAcks(connection, ackInput));
            logger.log("CONNECTED", -1, 0, host + ":" + port
                    + ";after_failure=" + afterFailure + ";tier=" + link.tier().label);
            runOnUiThread(() -> statusText.setText(
                    "Streaming to " + host + ":" + port
                            + " | Adaptive " + link.tier().label));
        } catch (Exception error) {
            try {
                candidate.close();
            } catch (IOException ignored) {
            }
            if (generation == connectionGeneration.get() && desiredStreaming) {
                logger.log("CONNECT_ERROR", -1, 0, readable(error));
                reconnectPending.set(false);
                scheduleReconnect("Connection failed: " + readable(error), generation);
                return;
            }
        } finally {
            if (!connected && generation != connectionGeneration.get()) {
                reconnectPending.set(false);
            }
        }
    }

    /** Reads phone acknowledgements until the connection fails or is replaced. */
    private void readAcks(Connection connection, DataInputStream input) {
        try {
            while (!connection.closed.get()) {
                StreamProtocol.Ack ack = StreamProtocol.readAck(input);
                link.onAck(ack.id, ack.receiverWallMs, SystemClock.elapsedRealtime());
            }
        } catch (IOException error) {
            if (!connection.closed.get()) {
                failConnection(connection, "Receiver channel failed: " + readable(error));
            }
        }
    }

    private void startLinkTicker() {
        if (linkTicker == null || linkTicker.isDone()) {
            linkTicker = linkScheduler.scheduleWithFixedDelay(
                    this::linkTick, LINK_TICK_MS, LINK_TICK_MS, TimeUnit.MILLISECONDS);
        }
    }

    /** Liveness, adaptation and heartbeats; runs off the UI thread and never blocks on I/O. */
    private void linkTick() {
        try {
            Connection connection = current.get();
            long nowMs = SystemClock.elapsedRealtime();
            if (connection == null || !desiredStreaming) {
                return;
            }
            if (link.livenessExpired(nowMs)) {
                failConnection(connection, "Liveness timeout: no ACK for "
                        + link.oldestUnackedAgeMs(nowMs) + " ms");
                return;
            }
            LinkController.Tier before = link.tier();
            LinkController.Tier after = link.evaluate(nowMs);
            if (after != before) {
                logger.log("QUALITY_CHANGED", sentFrames.get(), 0,
                        before.label + "->" + after.label
                                + ";rtt_ewma_ms=" + formatMs(link.rttEwmaMs())
                                + ";inflight=" + link.framesInFlight()
                                + ";window_skips=" + link.totalWindowSkips());
            }
            if (link.heartbeatDue(nowMs) && heartbeatBusy.compareAndSet(false, true)) {
                heartbeatExecutor.execute(() -> sendHeartbeat(connection));
            }
            if (nowMs - lastLinkStatsMs >= LINK_STATS_INTERVAL_MS) {
                lastLinkStatsMs = nowMs;
                LinkController.Stats stats = link.drainStats(nowMs);
                logger.log("LINK_STATS", sentFrames.get(), sentBytes.get(),
                        "tier=" + stats.tier.label
                                + ";rtt_ewma_ms=" + formatMs(stats.rttEwmaMs)
                                + ";encode_ewma_ms=" + formatMs(link.encodeEwmaMs())
                                + ";rtt_min_ms=" + formatMs(stats.rttMinMs)
                                + ";inflight=" + stats.framesInFlight
                                + ";oldest_unacked_ms=" + stats.oldestUnackedAgeMs
                                + ";window_skips=" + stats.windowSkips
                                + ";acks=" + stats.totalAcks
                                + ";clock_offset_ms="
                                + (Double.isNaN(stats.clockUncertaintyMs)
                                        ? "" : Long.toString(stats.clockOffsetMs))
                                + ";clock_uncertainty_ms="
                                + formatMs(stats.clockUncertaintyMs));
            }
        } catch (RuntimeException error) {
            logger.log("LINK_TICK_ERROR", -1, 0, readable(error));
        }
    }

    private void sendHeartbeat(Connection connection) {
        try {
            if (connection.closed.get() || !connection.writeLock.tryLock()) {
                return; // A frame write in progress already proves we are not idle.
            }
            try {
                long id = -heartbeatIds.incrementAndGet();
                long wallMs = System.currentTimeMillis();
                link.onHeartbeatSent(id, SystemClock.elapsedRealtime(), wallMs);
                StreamProtocol.writeHeartbeat(connection.output, id, wallMs);
            } finally {
                connection.writeLock.unlock();
            }
        } catch (IOException error) {
            if (!connection.closed.get()) {
                failConnection(connection, "Heartbeat failed: " + readable(error));
            }
        } finally {
            heartbeatBusy.set(false);
        }
    }

    private void stopStreaming(String reason) {
        if (desiredStreaming && sessionStartedMs > 0) {
            stoppedElapsedMs = Math.max(
                    0, SystemClock.elapsedRealtime() - sessionStartedMs);
        }
        desiredStreaming = false;
        connectionGeneration.incrementAndGet();
        synchronized (reconnectLock) {
            cancelPendingReconnectLocked();
            reconnectPending.set(false);
        }
        Connection active = current.getAndSet(null);
        boolean wasActive = active != null;
        if (active != null) {
            active.closeHard();
        }
        link.onDisconnected();
        releaseWifiLock();
        if (wasActive) {
            logger.log("STREAM_STOPPED", sentFrames.get(), sentBytes.get(), reason);
        }
        runOnUiThread(() -> {
            statusText.setText(reason);
            startButton.setEnabled(camera != null);
            stopButton.setEnabled(false);
        });
    }

    /** Idempotent per connection: only the first failure of the live connection reconnects. */
    private void failConnection(Connection connection, String reason) {
        connection.closeHard();
        if (!current.compareAndSet(connection, null)) {
            return;
        }
        link.onDisconnected();
        reconnectAfterFailure = true;
        logger.log("NETWORK_FAILURE", sentFrames.get(), sentBytes.get(), reason);
        if (desiredStreaming && connection.generation == connectionGeneration.get()) {
            scheduleReconnect(reason, connection.generation);
        }
    }

    private void scheduleReconnect(String reason, int generation) {
        long delayMs;
        int attempt;
        synchronized (reconnectLock) {
            if (!desiredStreaming || generation != connectionGeneration.get()
                    || current.get() != null) {
                return;
            }
            if (!reconnectPending.compareAndSet(false, true)) {
                return; // An attempt is already scheduled or running.
            }
            attempt = reconnectAttempt++;
            delayMs = RECONNECT_DELAYS_MS[Math.min(attempt, RECONNECT_DELAYS_MS.length - 1)];
            pendingReconnect = linkScheduler.schedule(
                    () -> connectionExecutor.execute(
                            () -> connect(activeHost, activePort, generation)),
                    delayMs, TimeUnit.MILLISECONDS);
        }
        logger.log("RECONNECT_SCHEDULED", sentFrames.get(), 0,
                "attempt=" + (attempt + 1) + ";delay_ms=" + delayMs);
        runOnUiThread(() -> statusText.setText(String.format(Locale.US,
                "%s | reconnecting in %.2f s (attempt %d)",
                reason, delayMs / 1000.0, attempt + 1)));
    }

    /** Called when Android reports a usable network: skip any remaining backoff delay. */
    private void expediteReconnect() {
        int generation = connectionGeneration.get();
        synchronized (reconnectLock) {
            if (!desiredStreaming || current.get() != null) {
                return;
            }
            ScheduledFuture<?> pending = pendingReconnect;
            if (pending == null || !pending.cancel(false)) {
                return; // Nothing waiting, or an attempt is already running.
            }
            pendingReconnect = null;
            reconnectPending.set(false);
            reconnectAttempt = 0;
        }
        scheduleReconnect("Network available", generation);
    }

    private void cancelPendingReconnectLocked() {
        if (pendingReconnect != null) {
            pendingReconnect.cancel(false);
            pendingReconnect = null;
        }
    }

    /**
     * Keeps Wi-Fi out of power-save while streaming. Without it the radio may doze between
     * frames and deliver them in bursts (Part C saw 1.1 s gaps followed by bursts of ~10
     * frames). Requires WAKE_LOCK.
     */
    @SuppressWarnings("deprecation") // FULL_HIGH_PERF is the only option on the Air 2's API 28.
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
                wifiLock = wifi.createWifiLock(mode, "CS536Sender:stream");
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

    private static String formatMs(double value) {
        return Double.isNaN(value) ? "" : String.format(Locale.US, "%.1f", value);
    }

    private void updateStats() {
        long nowMs = SystemClock.elapsedRealtime();
        long frames = sentFrames.get();
        long bytes = sentBytes.get();
        long elapsedMs = sessionStartedMs == 0
                ? 0
                : desiredStreaming
                ? Math.max(1, nowMs - sessionStartedMs)
                : stoppedElapsedMs;
        double fps = elapsedMs == 0 ? 0 : frames * 1000.0 / elapsedMs;
        double mbps = elapsedMs == 0 ? 0 : bytes * 8.0 / elapsedMs / 1000.0;
        if (nowMs > statsWindowStartMs) {
            currentFps = (frames - statsWindowFrames) * 1000.0 / (nowMs - statsWindowStartMs);
        }
        statsWindowFrames = frames;
        statsWindowStartMs = nowMs;
        LinkController.Tier tier = link.tier();
        statsText.setText(String.format(Locale.US,
                "Elapsed: %s | Network: %s Q%d %d FPS | RTT %s ms | in flight %d"
                        + " | Frames: %d | Busy drops: %d | Window skips: %d | Throttled: %d"
                        + " | now %.1f FPS (avg %.1f) | %.2f Mbps",
                formatElapsed(elapsedMs), tier.label, tier.jpegQuality, tier.targetFps,
                formatMs(link.rttEwmaMs()), link.framesInFlight(), frames,
                droppedFrames.get(), link.totalWindowSkips(), throttledFrames.get(),
                currentFps, fps, mbps));
        if (current.get() != null) {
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
        if (networkCallback != null) {
            try {
                getSystemService(ConnectivityManager.class)
                        .unregisterNetworkCallback(networkCallback);
            } catch (RuntimeException ignored) {
            }
            networkCallback = null;
        }
        linkScheduler.shutdownNow();
        connectionExecutor.shutdownNow();
        frameExecutor.shutdownNow();
        ackExecutor.shutdownNow();
        heartbeatExecutor.shutdownNow();
        recognitionExecutor.shutdownNow();
        mainHandler.removeCallbacks(coverGesturePoller);
        coverGestureExecutor.shutdownNow();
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

    private LinearLayout.LayoutParams buttonParams(int heightDp) {
        LinearLayout.LayoutParams params = new LinearLayout.LayoutParams(0, dp(heightDp), 1f);
        params.setMargins(dp(4), dp(4), dp(4), dp(4));
        return params;
    }

    /**
     * High-contrast button look: the button the touchpad has selected turns bright amber with
     * black text and a thick white outline, so it is obvious which button a tap will press.
     */
    private void styleButton(Button button) {
        StateListDrawable background = new StateListDrawable();
        background.addState(new int[]{-android.R.attr.state_enabled},
                buttonShape(Color.rgb(30, 38, 51), Color.rgb(55, 65, 81), 1));
        background.addState(new int[]{android.R.attr.state_pressed},
                buttonShape(Color.rgb(255, 160, 0), Color.WHITE, 3));
        background.addState(new int[]{android.R.attr.state_focused},
                buttonShape(Color.rgb(255, 213, 79), Color.WHITE, 3));
        background.addState(new int[]{},
                buttonShape(Color.rgb(42, 58, 85), Color.rgb(90, 110, 140), 1));
        button.setBackground(background);
        button.setStateListAnimator(null);
        button.setTextColor(new ColorStateList(
                new int[][]{
                        {-android.R.attr.state_enabled},
                        {android.R.attr.state_pressed},
                        {android.R.attr.state_focused},
                        {}},
                new int[]{Color.GRAY, Color.BLACK, Color.BLACK, Color.WHITE}));
        button.setAllCaps(false);
        button.setTypeface(Typeface.DEFAULT_BOLD);
    }

    private GradientDrawable buttonShape(int fill, int stroke, int strokeDp) {
        GradientDrawable shape = new GradientDrawable();
        shape.setColor(fill);
        shape.setCornerRadius(dp(8));
        shape.setStroke(dp(strokeDp), stroke);
        return shape;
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

