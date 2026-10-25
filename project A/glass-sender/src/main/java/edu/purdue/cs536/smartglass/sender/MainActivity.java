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
import android.view.SurfaceHolder;
import android.view.SurfaceView;
import android.view.View;
import android.view.WindowManager;
import android.widget.Button;
import android.widget.EditText;
import android.widget.LinearLayout;
import android.widget.TextView;
import android.widget.Toast;

import edu.purdue.cs536.smartglass.protocol.StreamProtocol;

import java.io.BufferedOutputStream;
import java.io.DataOutputStream;
import java.io.IOException;
import java.net.InetSocketAddress;
import java.net.Socket;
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
    private static final int JPEG_QUALITY = 65;

    private final Handler mainHandler = new Handler(Looper.getMainLooper());
    private final ExecutorService connectionExecutor = Executors.newSingleThreadExecutor();
    private final ExecutorService frameExecutor = Executors.newSingleThreadExecutor();
    private final AtomicBoolean frameBusy = new AtomicBoolean(false);
    private final AtomicInteger connectionGeneration = new AtomicInteger();
    private final AtomicLong sentFrames = new AtomicLong();
    private final AtomicLong sentBytes = new AtomicLong();
    private final AtomicLong droppedFrames = new AtomicLong();
    private final Object connectionLock = new Object();

    private SurfaceView preview;
    private EditText hostInput;
    private EditText portInput;
    private EditText rotationInput;
    private Button startButton;
    private Button stopButton;
    private TextView statusText;
    private TextView statsText;

    private Camera camera;
    private int previewWidth;
    private int previewHeight;
    private volatile boolean streaming;
    private volatile Socket socket;
    private volatile DataOutputStream output;
    private volatile long sessionStartedMs;
    private volatile int activeRotation;
    private volatile boolean pendingAutoStart;
    private SessionLogger logger;
    private SharedPreferences preferences;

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
        root.addView(preview, new LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT, 0, 1f));

        LinearLayout controls = new LinearLayout(this);
        controls.setOrientation(LinearLayout.VERTICAL);
        controls.setPadding(dp(12), dp(8), dp(12), dp(8));

        TextView title = text(getString(R.string.sender_title), 20, Color.WHITE);
        title.setGravity(Gravity.CENTER);
        controls.addView(title, matchWrap());

        LinearLayout addressRow = new LinearLayout(this);
        addressRow.setOrientation(LinearLayout.HORIZONTAL);
        hostInput = input(
                preferences.getString("host", "192.168.43.1"),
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
        statsText = text("Frames: 0 | Dropped: 0 | 0.00 Mbps", 13, Color.LTGRAY);
        controls.addView(statusText, matchWrap());
        controls.addView(statsText, matchWrap());
        root.addView(controls, new LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT,
                LinearLayout.LayoutParams.WRAP_CONTENT));
        setContentView(root);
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
        if (!frameBusy.compareAndSet(false, true)) {
            droppedFrames.incrementAndGet();
            returnCameraBuffer(source, data);
            return;
        }

        final long captureTimeMs = System.currentTimeMillis();
        final int width = previewWidth;
        final int height = previewHeight;
        final int rotation = activeRotation;
        frameExecutor.execute(() -> {
            try {
                long encodeStartedMs = SystemClock.elapsedRealtime();
                byte[] jpeg = JpegEncoder.encode(
                        data, width, height, JPEG_QUALITY, rotation);
                long frameId = sentFrames.get() + 1;
                DataOutputStream activeOutput = output;
                if (!streaming || activeOutput == null) {
                    return;
                }
                int outputWidth = rotation % 180 == 0 ? width : height;
                int outputHeight = rotation % 180 == 0 ? height : width;
                synchronized (connectionLock) {
                    if (!streaming || output != activeOutput) {
                        return;
                    }
                    StreamProtocol.writeFrame(
                            activeOutput,
                            frameId,
                            captureTimeMs,
                            outputWidth,
                            outputHeight,
                            rotation,
                            jpeg);
                }
                sentFrames.incrementAndGet();
                sentBytes.addAndGet(jpeg.length);
                logger.log("FRAME_SENT", frameId, jpeg.length,
                        "encode_ms=" + (SystemClock.elapsedRealtime() - encodeStartedMs)
                                + ";size=" + outputWidth + "x" + outputHeight);
            } catch (Exception error) {
                logger.log("STREAM_ERROR", sentFrames.get(), 0, readable(error));
                stopStreaming("Stream failed: " + readable(error));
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
        if (streaming || camera == null) {
            return;
        }
        String host = hostInput.getText().toString().trim();
        int port = parsePort(portInput.getText().toString());
        int rotation = parseRotation(true);
        if (host.isEmpty() || port < 1 || rotation < 0) {
            return;
        }
        preferences.edit()
                .putString("host", host)
                .putInt("port", port)
                .putInt("rotation", rotation)
                .apply();
        activeRotation = rotation;

        int generation = connectionGeneration.incrementAndGet();
        startButton.setEnabled(false);
        stopButton.setEnabled(true);
        statusText.setText("Connecting to " + host + ":" + port + "…");
        logger.log("CONNECTING", -1, 0, host + ":" + port);
        connectionExecutor.execute(() -> connect(host, port, generation));
    }

    private void connect(String host, int port, int generation) {
        Socket candidate = new Socket();
        try {
            candidate.connect(new InetSocketAddress(host, port), 5000);
            candidate.setTcpNoDelay(true);
            candidate.setKeepAlive(true);
            DataOutputStream candidateOutput = new DataOutputStream(
                    new BufferedOutputStream(candidate.getOutputStream(), 128 * 1024));
            StreamProtocol.writePreamble(candidateOutput);
            if (generation != connectionGeneration.get()) {
                candidate.close();
                return;
            }
            synchronized (connectionLock) {
                socket = candidate;
                output = candidateOutput;
                streaming = true;
            }
            sentFrames.set(0);
            sentBytes.set(0);
            droppedFrames.set(0);
            sessionStartedMs = SystemClock.elapsedRealtime();
            logger.log("CONNECTED", -1, 0, host + ":" + port);
            runOnUiThread(() -> statusText.setText("Streaming to " + host + ":" + port));
        } catch (Exception error) {
            try {
                candidate.close();
            } catch (IOException ignored) {
            }
            if (generation == connectionGeneration.get()) {
                logger.log("CONNECT_ERROR", -1, 0, readable(error));
                runOnUiThread(() -> {
                    statusText.setText("Connection failed: " + readable(error));
                    startButton.setEnabled(camera != null);
                    stopButton.setEnabled(false);
                });
            }
        }
    }

    private void stopStreaming(String reason) {
        connectionGeneration.incrementAndGet();
        boolean wasActive = streaming || socket != null;
        streaming = false;
        synchronized (connectionLock) {
            closeQuietly(output);
            closeQuietly(socket);
            output = null;
            socket = null;
        }
        if (wasActive) {
            logger.log("STREAM_STOPPED", sentFrames.get(), sentBytes.get(), reason);
        }
        runOnUiThread(() -> {
            statusText.setText(reason);
            startButton.setEnabled(camera != null);
            stopButton.setEnabled(false);
        });
    }

    private void updateStats() {
        long frames = sentFrames.get();
        long bytes = sentBytes.get();
        long elapsedMs = sessionStartedMs == 0
                ? 0 : Math.max(1, SystemClock.elapsedRealtime() - sessionStartedMs);
        double fps = elapsedMs == 0 ? 0 : frames * 1000.0 / elapsedMs;
        double mbps = elapsedMs == 0 ? 0 : bytes * 8.0 / elapsedMs / 1000.0;
        statsText.setText(String.format(Locale.US,
                "Frames: %d | Dropped: %d | %.1f FPS | %.2f Mbps",
                frames, droppedFrames.get(), fps, mbps));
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

