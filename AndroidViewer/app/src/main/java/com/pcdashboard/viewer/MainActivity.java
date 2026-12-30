package com.pcdashboard.viewer;

import android.app.Activity;
import android.net.LocalServerSocket;
import android.net.LocalSocket;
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
    private static final String CMD_SOCKET_NAME = "pcdashboard_cmd";
    private static final String CMD_SCHEME = "pcd://";
    private static final long CHECK_INTERVAL_MS = 1000L;
    private static final long MIN_HTML_BYTES = 128L;
    private static final int MISSING_GRACE_CHECKS = 4;

    private File dashboardFile;
    private WebView webView;
    private TextView message;
    private long lastLoadedModified = -1L;
    private long lastLoadedLength = -1L;
    private boolean hasLoadedOnce = false;
    private int missingCount = 0;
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
            if (!isActive || isFinishing()) return;

            File page = dashboardFile;
            boolean ready = page != null && page.exists() && page.length() >= MIN_HTML_BYTES;
            if (ready) {
                missingCount = 0;
                long modified = page.lastModified();
                long length = page.length();
                if (modified != lastLoadedModified || length != lastLoadedLength) {
                    lastLoadedModified = modified;
                    lastLoadedLength = length;
                    webView.loadUrl("file://" + page.getAbsolutePath());
                } else if (hasLoadedOnce && message.getVisibility() == View.VISIBLE) {
                    message.setVisibility(View.GONE);
                }
            } else {
                missingCount++;
                // Require several consecutive misses before showing the waiting screen so
                // transient USB transfers or filesystem updates never cause black flashes.
                if (!hasLoadedOnce || missingCount >= MISSING_GRACE_CHECKS) {
                    showMessage("Waiting for PcDashboard over USB...\nConnect the device to your PC and start PcDashboard.");
                    if (missingCount >= MISSING_GRACE_CHECKS) {
                        lastLoadedModified = -1L;
                        lastLoadedLength = -1L;
                    }
                }
            }
            handler.postDelayed(this, CHECK_INTERVAL_MS);
        }
    };

    private File resolveDashboardDir() {
        // App-specific external files directory requires ZERO storage permissions on Android 4.4 - 15.
        File base = getExternalFilesDir(null);
        if (base == null) {
            base = getFilesDir();
        }
        File dir = new File(base, "PCDashboard");
        if (!dir.exists()) {
            dir.mkdirs();
        }
        return dir;
    }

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

        File dir = resolveDashboardDir();
        dashboardFile = new File(dir, "index.html");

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

            @Override public void onPageFinished(WebView view, String url) {
                if (url != null && url.startsWith("file://")) {
                    hasLoadedOnce = true;
                    missingCount = 0;
                    if (message.getVisibility() == View.VISIBLE) {
                        message.setVisibility(View.GONE);
                    }
                }
            }
        });
        root.addView(webView, new FrameLayout.LayoutParams(-1, -1));

        message = new TextView(this);
        message.setTextColor(0xFFF5F5F5);
        message.setTextSize(18);
        message.setPadding(24, 24, 24, 24);
        message.setBackgroundColor(0xFF000000);
        message.setVisibility(View.GONE);
        root.addView(message, new FrameLayout.LayoutParams(-1, -1));
        setContentView(root);
    }

    @Override protected void onResume() {
        super.onResume();
        isActive = true;
        startCommandServer();
        handler.removeCallbacks(refresh);
        handler.post(refresh);
    }

    @Override protected void onPause() {
        isActive = false;
        handler.removeCallbacks(refresh);
        stopCommandServer();
        super.onPause();
    }

    private void showMessage(String text) {
        message.setText(text);
        if (message.getVisibility() != View.VISIBLE) {
            message.setVisibility(View.VISIBLE);
        }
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
