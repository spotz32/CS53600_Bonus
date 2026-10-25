package edu.purdue.cs536.smartglass.receiver;

import android.app.Activity;
import android.annotation.SuppressLint;
import android.content.Intent;
import android.content.SharedPreferences;
import android.graphics.Bitmap;
import android.graphics.BitmapFactory;
import android.graphics.Color;
import android.os.Build;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.os.SystemClock;
import android.text.InputType;
import android.view.Gravity;
import android.view.WindowManager;
import android.widget.Button;
import android.widget.EditText;
import android.widget.ImageView;
import android.widget.LinearLayout;
import android.widget.TextView;
import android.widget.Toast;

import java.net.Inet4Address;
import java.net.InetAddress;
import java.net.NetworkInterface;
import java.util.ArrayList;
import java.util.Collections;
import java.util.List;
import java.util.Locale;
import java.util.concurrent.atomic.AtomicBoolean;
import java.util.concurrent.atomic.AtomicLong;
import java.util.concurrent.atomic.AtomicReference;

/** Receives Air 2 JPEG frames, displays them, and relays them to a laptop browser. */
@SuppressLint("SetTextI18n") // This technical prototype intentionally displays live numeric state.
public final class MainActivity extends Activity
        implements StreamReceiver.Listener, RelayHttpServer.ErrorListener {
    private static final long TEST_DURATION_MS = 90_000;
    private static final long STALL_THRESHOLD_MS = 500;
    private static final long TEST_FAILURE_GAP_MS = 2_000;

    private final Handler mainHandler = new Handler(Looper.getMainLooper());
    private final AtomicLong receivedFrames = new AtomicLong();
    private final AtomicLong receivedBytes = new AtomicLong();
    private final AtomicLong droppedFrames = new AtomicLong();
    private final AtomicLong stalls = new AtomicLong();
    private final AtomicLong disconnects = new AtomicLong();
    private final AtomicReference<Bitmap> pendingBitmap = new AtomicReference<>();
    private final AtomicBoolean renderPosted = new AtomicBoolean(false);

    private ImageView videoView;
    private EditText streamPortInput;
    private EditText relayPortInput;
    private Button startButton;
    private Button stopButton;
    private Button testButton;
    private TextView addressText;
    private TextView statusText;
    private TextView statsText;
    private TextView testText;

    private StreamReceiver receiver;
    private RelayHttpServer relay;
    private SessionLogger logger;
    private SharedPreferences preferences;
    private Bitmap displayedBitmap;
    private volatile long serviceStartedMs;
    private volatile long lastFrameElapsedMs;
    private volatile long previousSequence = -1;
    private volatile long lastClockDeltaMs;
    private volatile String peer = "none";
    private volatile boolean autoTestPending;

    private volatile boolean testRunning;
    private volatile long testStartedMs;
    private volatile long testStartFrames;
    private volatile long testStartDisconnects;
    private volatile long testMaxGapMs;

    private final Runnable statsUpdater = new Runnable() {
        @Override
        public void run() {
            updateStatsAndTest();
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
        relay = new RelayHttpServer(this);
        buildInterface();
        applyIntentConfiguration(getIntent());
        refreshAddresses();
        mainHandler.post(statsUpdater);
        logger.log("APP_STARTED", -1, 0,
                Build.MANUFACTURER + " " + Build.MODEL
                        + "; Android=" + Build.VERSION.RELEASE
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

        TextView title = text(getString(R.string.receiver_title), 20, Color.WHITE);
        title.setGravity(Gravity.CENTER);
        controls.addView(title, matchWrap());

        addressText = text("Detecting local addresses…", 13, Color.LTGRAY);
        addressText.setTextIsSelectable(true);
        controls.addView(addressText, matchWrap());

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
        controls.addView(portRow, matchWrap());

        LinearLayout buttonRow = new LinearLayout(this);
        buttonRow.setOrientation(LinearLayout.HORIZONTAL);
        startButton = new Button(this);
        startButton.setText(R.string.start_receiver);
        startButton.setOnClickListener(view -> startServices());
        stopButton = new Button(this);
        stopButton.setText(R.string.stop_receiver);
        stopButton.setEnabled(false);
        stopButton.setOnClickListener(view -> stopServices("Stopped by user"));
        testButton = new Button(this);
        testButton.setText(R.string.run_test);
        testButton.setEnabled(false);
        testButton.setOnClickListener(view -> beginNinetySecondTest());
        buttonRow.addView(startButton, new LinearLayout.LayoutParams(0, dp(48), 1f));
        buttonRow.addView(stopButton, new LinearLayout.LayoutParams(0, dp(48), 1f));
        buttonRow.addView(testButton, new LinearLayout.LayoutParams(0, dp(48), 1f));
        controls.addView(buttonRow, matchWrap());

        statusText = text("Receiver stopped", 15, Color.rgb(122, 231, 199));
        statsText = text("Frames: 0 | 0.0 FPS | 0.00 Mbps", 13, Color.LTGRAY);
        testText = text("90-second test has not run", 13, Color.LTGRAY);
        controls.addView(statusText, matchWrap());
        controls.addView(statsText, matchWrap());
        controls.addView(testText, matchWrap());

        root.addView(controls, new LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT,
                LinearLayout.LayoutParams.WRAP_CONTENT));
        setContentView(root);
    }

    private void applyIntentConfiguration(Intent intent) {
        if (intent == null) {
            return;
        }
        int streamPort = intent.getIntExtra("stream_port", -1);
        int relayPort = intent.getIntExtra("relay_port", -1);
        if (streamPort > 0) {
            streamPortInput.setText(Integer.toString(streamPort));
        }
        if (relayPort > 0) {
            relayPortInput.setText(Integer.toString(relayPort));
        }
        autoTestPending = intent.getBooleanExtra("test_90s", false);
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
        testRunning = false;
        autoTestPending = false;
        logger.log("SERVICES_STOPPED", receivedFrames.get(), receivedBytes.get(), reason);
        statusText.setText(reason);
        startButton.setEnabled(true);
        stopButton.setEnabled(false);
        testButton.setEnabled(false);
        streamPortInput.setEnabled(true);
        relayPortInput.setEnabled(true);
    }

    private void resetSessionCounters() {
        receivedFrames.set(0);
        receivedBytes.set(0);
        droppedFrames.set(0);
        stalls.set(0);
        disconnects.set(0);
        previousSequence = -1;
        lastFrameElapsedMs = 0;
        lastClockDeltaMs = 0;
        peer = "none";
        testRunning = false;
        testText.setText("90-second test has not run");
    }

    @Override
    public void onListening(int port) {
        runOnUiThread(() -> statusText.setText("Listening for glasses on port " + port));
    }

    @Override
    public void onConnected(String connectedPeer) {
        peer = connectedPeer;
        logger.log("GLASSES_CONNECTED", -1, 0, connectedPeer);
        runOnUiThread(() -> statusText.setText("Glasses connected: " + connectedPeer));
    }

    @Override
    public void onFrame(LatestFrame frame) {
        long nowElapsed = SystemClock.elapsedRealtime();
        long previousFrameTime = lastFrameElapsedMs;
        long gapMs = previousFrameTime == 0 ? 0 : nowElapsed - previousFrameTime;
        lastFrameElapsedMs = nowElapsed;
        if (gapMs > STALL_THRESHOLD_MS) {
            stalls.incrementAndGet();
        }
        if (testRunning && gapMs > testMaxGapMs) {
            testMaxGapMs = gapMs;
        }
        long priorSequence = previousSequence;
        if (priorSequence >= 0 && frame.sequence > priorSequence + 1) {
            droppedFrames.addAndGet(frame.sequence - priorSequence - 1);
        }
        previousSequence = frame.sequence;
        receivedFrames.incrementAndGet();
        receivedBytes.addAndGet(frame.jpeg.length);
        lastClockDeltaMs = frame.receiveTimeMs - frame.captureTimeMs;
        relay.publish(frame);
        logger.log("FRAME_RECEIVED", frame.sequence, frame.jpeg.length,
                "clock_delta_ms=" + lastClockDeltaMs
                        + ";gap_ms=" + gapMs
                        + ";size=" + frame.width + "x" + frame.height);
        queueFrameForDisplay(frame.jpeg);

        if (autoTestPending && !testRunning) {
            autoTestPending = false;
            runOnUiThread(this::beginNinetySecondTest);
        }
    }

    private void queueFrameForDisplay(byte[] jpeg) {
        BitmapFactory.Options options = new BitmapFactory.Options();
        options.inPreferredConfig = Bitmap.Config.RGB_565;
        Bitmap bitmap = BitmapFactory.decodeByteArray(jpeg, 0, jpeg.length, options);
        if (bitmap == null) {
            logger.log("DECODE_ERROR", previousSequence, jpeg.length, "BitmapFactory returned null");
            return;
        }
        Bitmap replaced = pendingBitmap.getAndSet(bitmap);
        if (replaced != null && replaced != displayedBitmap) {
            replaced.recycle();
        }
        if (renderPosted.compareAndSet(false, true)) {
            runOnUiThread(this::renderLatestFrame);
        }
    }

    private void renderLatestFrame() {
        Bitmap next = pendingBitmap.getAndSet(null);
        if (next != null) {
            Bitmap previous = displayedBitmap;
            displayedBitmap = next;
            videoView.setImageBitmap(next);
            if (previous != null && previous != next && !previous.isRecycled()) {
                previous.recycle();
            }
            testButton.setEnabled(receiver.isRunning() && !testRunning);
        }
        renderPosted.set(false);
        if (pendingBitmap.get() != null && renderPosted.compareAndSet(false, true)) {
            runOnUiThread(this::renderLatestFrame);
        }
    }

    @Override
    public void onDisconnected(String reason) {
        disconnects.incrementAndGet();
        logger.log("GLASSES_DISCONNECTED", previousSequence, 0, reason);
        runOnUiThread(() -> {
            statusText.setText("Glasses disconnected; still listening: " + reason);
            testButton.setEnabled(false);
        });
    }

    @Override
    public void onError(String message) {
        logger.log("RECEIVER_ERROR", previousSequence, 0, message);
        runOnUiThread(() -> statusText.setText(message));
    }

    @Override
    public void onRelayError(String message) {
        logger.log("RELAY_ERROR", previousSequence, 0, message);
        runOnUiThread(() -> Toast.makeText(this, message, Toast.LENGTH_LONG).show());
    }

    private void beginNinetySecondTest() {
        long sinceLastFrame = lastFrameElapsedMs == 0
                ? Long.MAX_VALUE : SystemClock.elapsedRealtime() - lastFrameElapsedMs;
        if (!receiver.isRunning() || sinceLastFrame > 2_000) {
            showError("Start the stream and wait for live frames before running the test.");
            return;
        }
        testRunning = true;
        testStartedMs = SystemClock.elapsedRealtime();
        testStartFrames = receivedFrames.get();
        testStartDisconnects = disconnects.get();
        testMaxGapMs = 0;
        testButton.setEnabled(false);
        testText.setText("90-second test running…");
        logger.log("TEST_90S_STARTED", previousSequence, 0, "");
    }

    private void updateStatsAndTest() {
        long frames = receivedFrames.get();
        long bytes = receivedBytes.get();
        long elapsedMs = serviceStartedMs == 0
                ? 0 : Math.max(1, SystemClock.elapsedRealtime() - serviceStartedMs);
        double fps = elapsedMs == 0 ? 0 : frames * 1000.0 / elapsedMs;
        double mbps = elapsedMs == 0 ? 0 : bytes * 8.0 / elapsedMs / 1000.0;
        statsText.setText(String.format(Locale.US,
                "Frames: %d | Dropped: %d | Stalls: %d | %.1f FPS | %.2f Mbps"
                        + " | clock Δ: %d ms | laptop clients: %d",
                frames, droppedFrames.get(), stalls.get(), fps, mbps,
                lastClockDeltaMs, relay.clientCount()));

        if (testRunning) {
            long elapsed = SystemClock.elapsedRealtime() - testStartedMs;
            long remainingSeconds = Math.max(0, (TEST_DURATION_MS - elapsed + 999) / 1000);
            testText.setText("90-second test: " + remainingSeconds + " s remaining");
            if (elapsed >= TEST_DURATION_MS) {
                finishNinetySecondTest();
            }
        }
    }

    private void finishNinetySecondTest() {
        testRunning = false;
        long testFrames = receivedFrames.get() - testStartFrames;
        long testDisconnects = disconnects.get() - testStartDisconnects;
        boolean passed = testFrames >= 90
                && testDisconnects == 0
                && testMaxGapMs < TEST_FAILURE_GAP_MS;
        String result = String.format(Locale.US,
                "%s: %d frames; disconnects=%d; maximum gap=%d ms",
                passed ? "PASS" : "FAIL", testFrames, testDisconnects, testMaxGapMs);
        testText.setText("90-second test " + result);
        testText.setTextColor(passed ? Color.rgb(122, 231, 199) : Color.rgb(255, 128, 128));
        testButton.setEnabled(receiver.isRunning());
        logger.log(passed ? "TEST_90S_PASS" : "TEST_90S_FAIL",
                previousSequence, testFrames, result);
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
        relay.close();
        Bitmap pending = pendingBitmap.getAndSet(null);
        if (pending != null && !pending.isRecycled()) {
            pending.recycle();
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

