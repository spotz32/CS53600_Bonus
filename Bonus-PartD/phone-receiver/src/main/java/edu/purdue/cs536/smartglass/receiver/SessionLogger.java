package edu.purdue.cs536.smartglass.receiver;

import android.content.Context;
import android.os.SystemClock;
import android.util.Log;

import java.io.File;
import java.io.FileOutputStream;
import java.io.IOException;
import java.io.OutputStreamWriter;
import java.io.PrintWriter;
import java.nio.charset.StandardCharsets;
import java.text.SimpleDateFormat;
import java.util.Date;
import java.util.Locale;

/** Lightweight CSV event log for repeatable tests and troubleshooting. */
final class SessionLogger implements AutoCloseable {
    private static final String TAG = "CS536Receiver";

    private final long startedElapsedMs = SystemClock.elapsedRealtime();
    private final File file;
    private PrintWriter writer;

    SessionLogger(Context context) {
        File directory = new File(context.getFilesDir(), "logs");
        if (!directory.exists() && !directory.mkdirs()) {
            Log.w(TAG, "Could not create log directory: " + directory);
        }
        String timestamp = new SimpleDateFormat("yyyyMMdd-HHmmss", Locale.US).format(new Date());
        file = new File(directory, "receiver-" + timestamp + ".csv");
        try {
            writer = new PrintWriter(new OutputStreamWriter(
                    new FileOutputStream(file, true), StandardCharsets.UTF_8), true);
            writer.println("wall_time_ms,elapsed_ms,event,frame_id,bytes,detail");
        } catch (IOException error) {
            Log.e(TAG, "Could not open session log", error);
        }
    }

    synchronized void log(String event, long frameId, long bytes, String detail) {
        String safeDetail = detail == null ? "" : detail
                .replace(',', ';')
                .replace('\n', ' ')
                .replace('\r', ' ');
        String line = System.currentTimeMillis() + ","
                + (SystemClock.elapsedRealtime() - startedElapsedMs) + ","
                + event + "," + frameId + "," + bytes + "," + safeDetail;
        Log.i(TAG, line);
        if (writer != null) {
            writer.println(line);
        }
    }

    String path() {
        return file.getAbsolutePath();
    }

    @Override
    public synchronized void close() {
        if (writer != null) {
            writer.close();
            writer = null;
        }
    }
}

