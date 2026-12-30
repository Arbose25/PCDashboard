package com.pcdashboard.viewer;

import android.app.Activity;
import android.net.LocalServerSocket;
import android.net.LocalSocket;
import android.os.Bundle;
import android.os.Handler;
import android.util.Base64;
import android.view.View;
import android.view.WindowManager;
import android.webkit.JavascriptInterface;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.widget.FrameLayout;
import android.widget.TextView;
import java.io.BufferedReader;
import java.io.ByteArrayOutputStream;
import java.io.File;
import java.io.IOException;
import java.io.InputStream;
import java.io.InputStreamReader;
import java.io.OutputStream;
import java.nio.charset.Charset;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;

public class MainActivity extends Activity {
    private static final String CMD_SOCKET_NAME = "pcdashboard_cmd";
    private static final String CMD_SCHEME = "pcd://";
    private static final Charset UTF8 = Charset.forName("UTF-8");
    private static final long LEGACY_CHECK_INTERVAL_MS = 1000L;
    private static final long MIN_HTML_BYTES = 128L;
    private static final int MISSING_GRACE_CHECKS = 4;

    private File dashboardDir;
    private File dashboardFile;
    private WebView webView;
    private TextView message;

    private volatile boolean isActive = false;
    private volatile boolean liveMode = false;
    private volatile boolean pageReady = false;
    private volatile boolean legacyLoaded = false;
    private boolean hasLoadedOnce = false;
    private long lastLoadedModified = -1L;
    private long lastLoadedLength = -1L;
    private int missingCount = 0;

    private String baobaoInitJs = "";
    private volatile String lastStateJson = null;

    private LocalServerSocket serverSocket;
    private volatile LocalSocket clientSocket;
    private volatile OutputStream clientOut;
    private Thread serverThread;
    private final Object socketLock = new Object();
    private ExecutorService cmdExecutor;

    private final Handler handler = new Handler();

    // Only used when talking to an older PC monitor that does not speak live v2 JSON over the socket.
    private final Runnable legacyFallbackCheck = new Runnable() {
        @Override public void run() {
            if (!isActive || isFinishing() || liveMode) return;

            File page = dashboardFile;
            boolean ready = page != null && page.exists() && page.length() >= MIN_HTML_BYTES;
            if (ready) {
                missingCount = 0;
                long modified = page.lastModified();
                long length = page.length();
                if (!legacyLoaded || modified != lastLoadedModified || length != lastLoadedLength) {
                    lastLoadedModified = modified;
                    lastLoadedLength = length;
                    legacyLoaded = true;
                    pageReady = false;
                    webView.loadUrl("file://" + page.getAbsolutePath());
                } else if (hasLoadedOnce && message.getVisibility() == View.VISIBLE) {
                    message.setVisibility(View.GONE);
                }
            } else {
                missingCount++;
                if (!hasLoadedOnce || missingCount >= MISSING_GRACE_CHECKS) {
                    showMessage("Waiting for PcDashboard over USB...\nConnect the device to your PC and start PcDashboard.");
                    if (missingCount >= MISSING_GRACE_CHECKS) {
                        lastLoadedModified = -1L;
                        lastLoadedLength = -1L;
                    }
                }
            }
            handler.postDelayed(this, LEGACY_CHECK_INTERVAL_MS);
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

    private byte[] readAssetBytes(String name) {
        InputStream in = null;
        try {
            in = getAssets().open(name);
            ByteArrayOutputStream out = new ByteArrayOutputStream(4096);
            byte[] buf = new byte[2048];
            int n;
            while ((n = in.read(buf)) != -1) {
                out.write(buf, 0, n);
            }
            return out.toByteArray();
        } catch (IOException ignored) {
            return null;
        } finally {
            if (in != null) {
                try { in.close(); } catch (IOException ignored) {}
            }
        }
    }

    private String readAssetText(String name) {
        byte[] data = readAssetBytes(name);
        if (data == null) return null;
        return new String(data, UTF8);
    }

    private String buildBaobaoInitJs() {
        String[] keys = new String[] { "happy", "fine", "sad" };
        StringBuilder sb = new StringBuilder(11000);
        sb.append("window.PCD_BAOBAO={");
        boolean first = true;
        for (int i = 0; i < keys.length; i++) {
            String key = keys[i];
            byte[] png = readAssetBytes("baobao_" + key + ".png");
            if (png == null || png.length == 0) continue;
            if (!first) sb.append(',');
            first = false;
            sb.append('"').append(key).append("\":\"data:image/png;base64,");
            sb.append(Base64.encodeToString(png, Base64.NO_WRAP));
            sb.append('"');
        }
        sb.append("};");
        return sb.toString();
    }

    private void loadBundledDashboard() {
        String html = readAssetText("dashboard.html");
        if (html == null || webView == null) return;
        pageReady = false;
        legacyLoaded = false;
        String baseUrl = "file://" + dashboardDir.getAbsolutePath() + "/";
        webView.loadDataWithBaseURL(baseUrl, html, "text/html", "UTF-8", null);
    }

    private static String sanitizeJsonForJs(String json) {
        if (json == null) return "null";
        // Chromium 30 treats raw U+2028/U+2029 inside JS literals as line terminators.
        return json.replace("\u2028", "\\u2028").replace("\u2029", "\\u2029");
    }

    private void evalJs(String script) {
        if (webView == null || isFinishing()) return;
        webView.evaluateJavascript(script, null);
    }

    private void applyLivePayloadOnUi(final String fnName, final String json) {
        handler.post(new Runnable() {
            @Override public void run() {
                if (!isActive || isFinishing() || webView == null) return;
                liveMode = true;
                hasLoadedOnce = true;
                missingCount = 0;
                handler.removeCallbacks(legacyFallbackCheck);

                if (legacyLoaded) {
                    loadBundledDashboard();
                    return;
                }
                if (!pageReady) {
                    return;
                }
                if (message.getVisibility() == View.VISIBLE) {
                    message.setVisibility(View.GONE);
                }
                evalJs(fnName + "(" + sanitizeJsonForJs(json) + ");");
            }
        });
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
                        final LocalSocket accepted = localServer.accept();
                        OutputStream outStream;
                        InputStream inStream;
                        try {
                            outStream = accepted.getOutputStream();
                            inStream = accepted.getInputStream();
                        } catch (IOException e) {
                            try { accepted.close(); } catch (IOException ignored) {}
                            continue;
                        }
                        synchronized (socketLock) {
                            closeClientLocked();
                            if (!isActive) {
                                try { accepted.close(); } catch (IOException ignored) {}
                                break;
                            }
                            clientSocket = accepted;
                            clientOut = outStream;
                        }
                        // Announce fast full-duplex JSON mode to the PC monitor immediately.
                        try {
                            outStream.write("HELLO v2\n".getBytes(UTF8));
                            outStream.flush();
                        } catch (IOException e) {
                            synchronized (socketLock) {
                                if (clientSocket == accepted) {
                                    closeClientLocked();
                                }
                            }
                            continue;
                        }

                        // Read instant STATE/SPOTIFY JSON pushes from the PC monitor on this thread.
                        BufferedReader reader = null;
                        try {
                            reader = new BufferedReader(new InputStreamReader(inStream, UTF8), 8192);
                            String line;
                            while (isActive && (line = reader.readLine()) != null) {
                                if (line.startsWith("STATE ")) {
                                    String json = line.substring(6).trim();
                                    if (json.length() > 1) {
                                        lastStateJson = json;
                                        applyLivePayloadOnUi("window.pcdApplyState", json);
                                    }
                                } else if (line.startsWith("SPOTIFY ")) {
                                    String json = line.substring(8).trim();
                                    if (json.length() > 1) {
                                        applyLivePayloadOnUi("window.pcdApplySpotify", json);
                                    }
                                }
                            }
                        } catch (IOException ignored) {
                            // Disconnected or paused; wait for next PC connection.
                        } finally {
                            if (reader != null) {
                                try { reader.close(); } catch (IOException ignored) {}
                            }
                            synchronized (socketLock) {
                                if (clientSocket == accepted) {
                                    closeClientLocked();
                                }
                            }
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
        if (!isAllowedCommand(cmd)) return;
        final ExecutorService exec = cmdExecutor;
        if (exec == null) return;
        try {
            exec.execute(new Runnable() {
                @Override public void run() {
                    OutputStream out;
                    synchronized (socketLock) {
                        out = clientOut;
                    }
                    if (out == null) return;
                    try {
                        out.write((cmd + "\n").getBytes(UTF8));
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

    private final class JsBridge {
        @JavascriptInterface
        public void cmd(String command) {
            if (command == null) return;
            sendCommand(command.trim().toLowerCase());
        }
    }

    @Override public void onCreate(Bundle state) {
        super.onCreate(state);
        getWindow().addFlags(
            WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON |
            WindowManager.LayoutParams.FLAG_FULLSCREEN
        );

        dashboardDir = resolveDashboardDir();
        dashboardFile = new File(dashboardDir, "index.html");
        baobaoInitJs = buildBaobaoInitJs();

        FrameLayout root = new FrameLayout(this);
        root.setBackgroundColor(0xFF000000);

        webView = new WebView(this);
        webView.setBackgroundColor(0xFF000000);
        webView.setVerticalScrollBarEnabled(false);
        webView.setHorizontalScrollBarEnabled(false);
        webView.setOverScrollMode(View.OVER_SCROLL_NEVER);
        webView.setOnLongClickListener(new View.OnLongClickListener() {
            @Override public boolean onLongClick(View v) {
                return true;
            }
        });

        WebSettings settings = webView.getSettings();
        settings.setJavaScriptEnabled(true);
        settings.setDomStorageEnabled(false);
        settings.setAllowFileAccess(true);
        settings.setAllowFileAccessFromFileURLs(false);
        settings.setAllowUniversalAccessFromFileURLs(false);
        settings.setCacheMode(WebSettings.LOAD_DEFAULT);
        settings.setDefaultTextEncodingName("UTF-8");

        webView.addJavascriptInterface(new JsBridge(), "PCD");
        webView.setWebViewClient(new WebViewClient() {
            @Override public boolean shouldOverrideUrlLoading(WebView view, String url) {
                if (url != null && url.startsWith(CMD_SCHEME)) {
                    String cmd = url.substring(CMD_SCHEME.length()).toLowerCase();
                    sendCommand(cmd);
                    return true;
                }
                return true;
            }

            @Override public void onPageFinished(WebView view, String url) {
                if (legacyLoaded) {
                    if (url != null && url.startsWith("file://")) {
                        hasLoadedOnce = true;
                        missingCount = 0;
                        if (message.getVisibility() == View.VISIBLE) {
                            message.setVisibility(View.GONE);
                        }
                    }
                    return;
                }
                pageReady = true;
                if (baobaoInitJs.length() > 0) {
                    evalJs(baobaoInitJs);
                }
                String pending = lastStateJson;
                if (pending != null && pending.length() > 1) {
                    hasLoadedOnce = true;
                    if (message.getVisibility() == View.VISIBLE) {
                        message.setVisibility(View.GONE);
                    }
                    evalJs("window.pcdApplyState(" + sanitizeJsonForJs(pending) + ");");
                }
            }
        });
        root.addView(webView, new FrameLayout.LayoutParams(-1, -1));

        message = new TextView(this);
        message.setTextColor(0xFFF5F5F5);
        message.setTextSize(18);
        message.setPadding(24, 24, 24, 24);
        message.setBackgroundColor(0xFF000000);
        message.setText("Waiting for PcDashboard over USB...\nConnect the device to your PC and start PcDashboard.");
        message.setVisibility(View.VISIBLE);
        root.addView(message, new FrameLayout.LayoutParams(-1, -1));
        setContentView(root);

        loadBundledDashboard();
    }

    @Override protected void onResume() {
        super.onResume();
        isActive = true;
        if (webView != null) {
            webView.onResume();
        }
        startCommandServer();
        handler.removeCallbacks(legacyFallbackCheck);
        if (!liveMode) {
            handler.postDelayed(legacyFallbackCheck, 1200L);
        }
    }

    @Override protected void onPause() {
        isActive = false;
        handler.removeCallbacks(legacyFallbackCheck);
        stopCommandServer();
        if (webView != null) {
            webView.onPause();
        }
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
        handler.removeCallbacks(legacyFallbackCheck);
        stopCommandServer();
        if (webView != null) {
            webView.stopLoading();
            webView.removeJavascriptInterface("PCD");
            webView.destroy();
            webView = null;
        }
        super.onDestroy();
    }
}
