package com.pcdashboard.viewer;

import android.app.Activity;
import android.os.Bundle;
import android.os.Build;
import android.content.pm.PackageManager;
import android.os.Handler;
import android.view.View;
import android.view.WindowManager;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.widget.TextView;
import android.widget.FrameLayout;
import java.io.File;

public class MainActivity extends Activity {
    private static final String DASHBOARD = "/sdcard/PCDashboard/index.html";
    private static final long REFRESH_MS = 10000L;

    private WebView webView;
    private TextView message;
    private final Handler handler = new Handler();
    private final Runnable refresh = new Runnable() {
        @Override public void run() {
            File page = new File(DASHBOARD);
            if (page.exists() && page.length() > 0) {
                if (message.getVisibility() == View.VISIBLE) message.setVisibility(View.GONE);
                webView.loadUrl("file://" + DASHBOARD);
            } else {
                showMessage("Waiting for PC Dashboard over USB…\nConnect the tablet to your PC and start PC Dashboard.");
            }
            handler.postDelayed(this, REFRESH_MS);
        }
    };

    @Override public void onCreate(Bundle state) {
        super.onCreate(state);
        getWindow().addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);
        FrameLayout root = new FrameLayout(this);
        root.setBackgroundColor(0xFF050505);

        webView = new WebView(this);
        WebSettings settings = webView.getSettings();
        settings.setJavaScriptEnabled(false);
        settings.setDomStorageEnabled(false);
        settings.setAllowFileAccess(true);
        settings.setDefaultTextEncodingName("UTF-8");
        webView.setWebViewClient(new WebViewClient());
        root.addView(webView, new FrameLayout.LayoutParams(-1, -1));

        message = new TextView(this);
        message.setTextColor(0xFFFFFFFF);
        message.setTextSize(18);
        message.setPadding(24, 24, 24, 24);
        message.setBackgroundColor(0xFF050505);
        root.addView(message, new FrameLayout.LayoutParams(-1, -1));
        setContentView(root);

        // Android 6+ requires runtime permission for shared-storage HTML files.
        if (Build.VERSION.SDK_INT >= 23 &&
            checkSelfPermission(android.Manifest.permission.READ_EXTERNAL_STORAGE)
                != PackageManager.PERMISSION_GRANTED) {
            requestPermissions(
                new String[]{android.Manifest.permission.READ_EXTERNAL_STORAGE}, 41
            );
        } else {
            handler.post(refresh);
        }
    }

    @Override public void onRequestPermissionsResult(
        int requestCode, String[] permissions, int[] grantResults) {
        super.onRequestPermissionsResult(requestCode, permissions, grantResults);
        if (requestCode == 41) {
            if (grantResults.length > 0 &&
                grantResults[0] == PackageManager.PERMISSION_GRANTED) {
                handler.post(refresh);
            } else {
                showMessage("Storage permission is required to display the USB dashboard.\nPlease grant storage access in Android app settings.");
            }
        }
    }

    private void showMessage(String text) {
        message.setText(text);
        message.setVisibility(View.VISIBLE);
    }

    @Override public void onDestroy() {
        handler.removeCallbacks(refresh);
        if (webView != null) {
            webView.stopLoading();
            webView.destroy();
        }
        super.onDestroy();
    }
}
