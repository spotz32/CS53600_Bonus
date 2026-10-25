package edu.purdue.cs536.smartglass;

import android.app.Activity;
import android.graphics.Color;
import android.os.Build;
import android.os.Bundle;
import android.view.Gravity;
import android.view.View;
import android.view.WindowManager;
import android.widget.Button;
import android.widget.LinearLayout;
import android.widget.TextView;

import java.util.Locale;

/**
 * First Part A checkpoint: prove that the same repository can build, install, and
 * launch an application on the smart glasses and the Android phone.
 */
public final class MainActivity extends Activity {

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        getWindow().addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);

        LinearLayout root = new LinearLayout(this);
        root.setOrientation(LinearLayout.VERTICAL);
        root.setGravity(Gravity.CENTER);
        root.setPadding(dp(32), dp(24), dp(32), dp(24));
        root.setBackgroundColor(Color.rgb(13, 20, 32));

        TextView heading = new TextView(this);
        heading.setText(R.string.hello_title);
        heading.setTextColor(Color.WHITE);
        heading.setTextSize(28);
        heading.setGravity(Gravity.CENTER);

        TextView status = new TextView(this);
        status.setText(R.string.hello_status);
        status.setTextColor(Color.rgb(122, 231, 199));
        status.setTextSize(18);
        status.setGravity(Gravity.CENTER);
        status.setPadding(0, dp(12), 0, dp(8));

        TextView device = new TextView(this);
        device.setText(getString(R.string.device_format, deviceName()));
        device.setTextColor(Color.LTGRAY);
        device.setTextSize(15);
        device.setGravity(Gravity.CENTER);
        device.setPadding(0, 0, 0, dp(20));

        Button inputTest = new Button(this);
        inputTest.setText(R.string.input_test_ready);
        inputTest.setAllCaps(false);
        inputTest.setFocusable(true);
        inputTest.setFocusableInTouchMode(true);
        inputTest.setOnClickListener(view -> {
            inputTest.setText(R.string.input_test_success);
            status.setText(R.string.input_status_success);
        });

        root.addView(heading, wrapContent());
        root.addView(status, wrapContent());
        root.addView(device, wrapContent());
        root.addView(inputTest, wrapContent());

        setContentView(root);
        inputTest.requestFocus();
    }

    private LinearLayout.LayoutParams wrapContent() {
        return new LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.WRAP_CONTENT,
                LinearLayout.LayoutParams.WRAP_CONTENT
        );
    }

    private String deviceName() {
        String manufacturer = Build.MANUFACTURER == null ? "Unknown" : Build.MANUFACTURER;
        String model = Build.MODEL == null ? "device" : Build.MODEL;
        return String.format(Locale.US, "%s %s (Android %s)",
                manufacturer, model, Build.VERSION.RELEASE);
    }

    private int dp(int value) {
        return Math.round(value * getResources().getDisplayMetrics().density);
    }
}

