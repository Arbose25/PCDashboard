package com.pcdashboard.viewer;

import android.app.Activity;
import android.content.pm.PackageManager;
import android.os.Build;
import android.os.Bundle;
import android.os.Handler;
import android.view.View;
import android.view.WindowManager;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.widget.FrameLayout;
import android.widget.TextView;
import java.io.File;

public class MainActivity extends Activity {
    private static final String DASHBOARD = "/sdcard/PCDashboard/index.html";
    private static final long CHECK_INTERVAL_MS = 1000L;

    private WebView webView;
    private TextView message;
    private long lastLoadedModified = -1L;
    private long lastLoadedLength = -1L;
    private boolean permissionReady = false;
    private boolean isActive = false;

    private final Handler handler = new Handler();
    private final Runnable refresh = new Runnable() {
        @Override public void run() {
            if (!isActive) return;

            File page = new File(DASHBOARD);
            if (page.exists() && page.length() > 0) {
                long modified = page.lastModified();
                long length = page.length();
                if (message.getVisibility() == View.VISIBLE) {
                    message.setVisibility(View.GONE);
                }
                if (modified != lastLoadedModified || length != lastLoadedLength) {
                    lastLoadedModified = modified;
                    lastLoadedLength = length;
                    // Clear RAM-only image cache so Android 4.4 WebView releases old artwork bitmaps
                    // and never serves stale local file:// album covers.
                    webView.clearCache(false);
                    webView.loadUrl("file://" + DASHBOARD);
                }
            } else {
                lastLoadedModified = -1L;
                lastLoadedLength = -1L;
                showMessage("Waiting for PC Dashboard over USB...\nConnect the tablet to your PC and start PC Dashboard.");
            }
            handler.postDelayed(this, CHECK_INTERVAL_MS);
        }
    };

    @Override public void onCreate(Bundle state) {
        super.onCreate(state);
        getWindow().addFlags(
            WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON |
            WindowManager.LayoutParams.FLAG_FULLSCREEN
        );

        FrameLayout root = new FrameLayout(this);
        root.setBackgroundColor(0xFF000000);

        webView = new WebView(this);
        webView.setBackgroundColor(0xFF000000);
        webView.setVerticalScrollBarEnabled(false);
        webView.setHorizontalScrollBarEnabled(false);
        WebSettings settings = webView.getSettings();
        settings.setJavaScriptEnabled(false);
        settings.setDomStorageEnabled(false);
        settings.setAllowFileAccess(true);
        settings.setCacheMode(WebSettings.LOAD_NO_CACHE);
        settings.setDefaultTextEncodingName("UTF-8");
        webView.setWebViewClient(new WebViewClient());
        root.addView(webView, new FrameLayout.LayoutParams(-1, -1));

        message = new TextView(this);
        message.setTextColor(0xFFF5F5F5);
        message.setTextSize(18);
        message.setPadding(24, 24, 24, 24);
        message.setBackgroundColor(0xFF000000);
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
            permissionReady = true;
        }
    }

    @Override protected void onResume() {
        super.onResume();
        isActive = true;
        if (permissionReady) {
            handler.removeCallbacks(refresh);
            handler.post(refresh);
        }
    }

    @Override protected void onPause() {
        isActive = false;
        handler.removeCallbacks(refresh);
        super.onPause();
    }

    @Override public void onRequestPermissionsResult(
        int requestCode, String[] permissions, int[] grantResults) {
        super.onRequestPermissionsResult(requestCode, permissions, grantResults);
        if (requestCode == 41) {
            if (grantResults.length > 0 &&
                grantResults[0] == PackageManager.PERMISSION_GRANTED) {
                permissionReady = true;
                if (isActive) {
                    handler.removeCallbacks(refresh);
                    handler.post(refresh);
                }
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
        isActive = false;
        handler.removeCallbacks(refresh);
        if (webView != null) {
            webView.stopLoading();
            webView.destroy();
        }
        super.onDestroy();
    }
}
