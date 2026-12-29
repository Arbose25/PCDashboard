package com.pcdashboard.viewer;

import android.app.Activity;
import android.content.pm.PackageManager;
import android.net.LocalServerSocket;
import android.net.LocalSocket;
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
import java.io.IOException;
import java.io.OutputStream;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;

public class MainActivity extends Activity {
    private static final String DASHBOARD = "/sdcard/PCDashboard/index.html";
    private static final String CMD_SOCKET_NAME = "pcdashboard_cmd";
    private static final String CMD_SCHEME = "pcd://";
    private static final long CHECK_INTERVAL_MS = 1000L;

    private WebView webView;
    private TextView message;
    private long lastLoadedModified = -1L;
    private long lastLoadedLength = -1L;
    private boolean permissionReady = false;
    private volatile boolean isActive = false;

    private LocalServerSocket serverSocket;
    private volatile LocalSocket clientSocket;
    private volatile OutputStream clientOut;
    private Thread serverThread;
    private final Object socketLock = new Object();
    private ExecutorService cmdExecutor;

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
                showMessage("Waiting for PC Dashboard over USB...\nConnect the device to your PC and start PC Dashboard.");
            }
            handler.postDelayed(this, CHECK_INTERVAL_MS);
        }
    };

    private void startCommandServer() {
        stopCommandServer();
        cmdExecutor = Executors.newSingleThreadExecutor();
        serverThread = new Thread(new Runnable() {
            @Override public void run() {
                LocalServerSocket localServer = null;
                try {
                    localServer = new LocalServerSocket(CMD_SOCKET_NAME);
                    synchronized (socketLock) {
                        serverSocket = localServer;
                    }
                    while (isActive) {
                        LocalSocket accepted = localServer.accept();
                        synchronized (socketLock) {
                            closeClientLocked();
                            if (!isActive) {
                                try { accepted.close(); } catch (IOException ignored) {}
                                break;
                            }
                            clientSocket = accepted;
                            clientOut = accepted.getOutputStream();
                        }
                    }
                } catch (IOException ignored) {
                    // Socket closed on pause/destroy or already shutting down.
                } finally {
                    synchronized (socketLock) {
                        closeClientLocked();
                        if (serverSocket == localServer) {
                            serverSocket = null;
                        }
                    }
                    if (localServer != null) {
                        try { localServer.close(); } catch (IOException ignored) {}
                    }
                }
            }
        }, "PCD-CmdServer");
        serverThread.setDaemon(true);
        serverThread.start();
    }

    private void closeClientLocked() {
        if (clientOut != null) {
            try { clientOut.close(); } catch (IOException ignored) {}
            clientOut = null;
        }
        if (clientSocket != null) {
            try { clientSocket.close(); } catch (IOException ignored) {}
            clientSocket = null;
        }
    }

    private void stopCommandServer() {
        LocalServerSocket toClose;
        synchronized (socketLock) {
            closeClientLocked();
            toClose = serverSocket;
            serverSocket = null;
        }
        if (toClose != null) {
            try { toClose.close(); } catch (IOException ignored) {}
        }
        if (serverThread != null) {
            serverThread.interrupt();
            serverThread = null;
        }
        if (cmdExecutor != null) {
            cmdExecutor.shutdownNow();
            cmdExecutor = null;
        }
    }

    private boolean isAllowedCommand(String cmd) {
        return "shuffle".equals(cmd)
            || "prev".equals(cmd)
            || "play".equals(cmd)
            || "next".equals(cmd)
            || "repeat".equals(cmd);
    }

    private void sendCommand(final String cmd) {
        if (!isAllowedCommand(cmd) || cmdExecutor == null) return;
        final ExecutorService exec = cmdExecutor;
        try {
            exec.execute(new Runnable() {
                @Override public void run() {
                    OutputStream out;
                    synchronized (socketLock) {
                        out = clientOut;
                    }
                    if (out == null) return;
                    try {
                        out.write((cmd + "\n").getBytes("UTF-8"));
                        out.flush();
                    } catch (IOException ignored) {
                        synchronized (socketLock) {
                            closeClientLocked();
                        }
                    }
                }
            });
        } catch (RuntimeException ignored) {
            // Executor already shutting down.
        }
    }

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
        webView.setWebViewClient(new WebViewClient() {
            @Override public boolean shouldOverrideUrlLoading(WebView view, String url) {
                if (url != null && url.startsWith(CMD_SCHEME)) {
                    String cmd = url.substring(CMD_SCHEME.length()).toLowerCase();
                    sendCommand(cmd);
                    return true;
                }
                return false;
            }
        });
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
        startCommandServer();
        if (permissionReady) {
            handler.removeCallbacks(refresh);
            handler.post(refresh);
        }
    }

    @Override protected void onPause() {
        isActive = false;
        handler.removeCallbacks(refresh);
        stopCommandServer();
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
        stopCommandServer();
        if (webView != null) {
            webView.stopLoading();
            webView.destroy();
        }
        super.onDestroy();
    }
}
