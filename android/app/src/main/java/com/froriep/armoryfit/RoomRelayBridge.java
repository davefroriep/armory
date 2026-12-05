package com.froriep.armoryfit;

import android.content.Context;
import android.net.wifi.WifiManager;
import android.os.Build;
import android.util.Log;

import org.json.JSONObject;

import java.io.BufferedReader;
import java.io.ByteArrayOutputStream;
import java.io.InputStream;
import java.io.InputStreamReader;
import java.io.OutputStream;
import java.net.HttpURLConnection;
import java.net.URL;
import java.net.URLEncoder;
import java.nio.charset.StandardCharsets;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.ScheduledExecutorService;
import java.util.concurrent.ScheduledFuture;
import java.util.concurrent.TimeUnit;

/**
 * Native background bridge for Room Voice SSE, OptiPlex HTTP JSON calls, and 1 Hz Wallboard/hold ticks
 * while the screen is off or Armory Fit is minimized (bypassing Android WebView timer/fetch throttling).
 */
final class RoomRelayBridge {
    private static final String TAG = "ArmoryRoomRelay";

    interface HttpCallback {
        void onResult(boolean ok, int status, String body, String error);
    }

    private static final Object LOCK = new Object();
    private static final ExecutorService HTTP_EXEC = Executors.newFixedThreadPool(4, r -> {
        Thread t = new Thread(r, "ArmoryNativeHttp");
        t.setDaemon(true);
        return t;
    });

    private static Context appCtx;
    private static WifiManager.WifiLock wifiLock;

    private static volatile boolean streamEnabled = false;
    private static volatile boolean sseConnected = false;
    private static volatile boolean wakeFromSleep = false;
    private static String streamBaseUrl = "";
    private static String streamWakeWord = "armory";
    private static long lastEventId = 0L;
    private static int streamGen = 0;
    private static Thread streamThread;
    private static HttpURLConnection activeConn;

    private static boolean wallboardActive = false;
    private static ScheduledExecutorService tickExec;
    private static ScheduledFuture<?> tickFuture;

    private RoomRelayBridge() {}

    static void setStream(
            Context c,
            boolean enabled,
            String baseUrl,
            String wakeWord,
            long afterId,
            boolean forceReconnect
    ) {
        String cleanUrl = baseUrl != null ? baseUrl.trim().replaceAll("/+$", "") : "";
        String cleanWake = (wakeWord != null && !wakeWord.trim().isEmpty()) ? wakeWord.trim() : "armory";
        if (enabled && cleanUrl.isEmpty()) enabled = false;

        synchronized (LOCK) {
            if (c != null) appCtx = c.getApplicationContext();
            if (afterId > lastEventId) lastEventId = afterId;

            if (!enabled) {
                streamEnabled = false;
                sseConnected = false;
                streamGen++;
                closeActiveConnLocked();
                interruptStreamThreadLocked();
                updateWifiLockLocked();
                return;
            }

            boolean sameConfig = streamEnabled
                    && cleanUrl.equals(streamBaseUrl)
                    && cleanWake.equals(streamWakeWord)
                    && streamThread != null
                    && streamThread.isAlive();
            if (sameConfig && !forceReconnect) {
                updateWifiLockLocked();
                return;
            }

            streamEnabled = true;
            sseConnected = false;
            streamBaseUrl = cleanUrl;
            streamWakeWord = cleanWake;
            final int myGen = ++streamGen;
            closeActiveConnLocked();
            interruptStreamThreadLocked();
            updateWifiLockLocked();

            Thread t = new Thread(() -> runSseLoop(myGen), "ArmoryRoomSse-" + myGen);
            t.setDaemon(true);
            streamThread = t;
            t.start();
        }
    }

    static void setWallboardActive(Context c, boolean active) {
        synchronized (LOCK) {
            if (c != null) appCtx = c.getApplicationContext();
            wallboardActive = active;
            updateWifiLockLocked();
            syncTickScheduleLocked();
        }
    }

    static void onAppVisibilityChanged(Context c, boolean visible) {
        synchronized (LOCK) {
            if (c != null) appCtx = c.getApplicationContext();
            syncTickScheduleLocked();
            if (visible && streamEnabled && !sseConnected && streamThread != null && streamThread.isAlive()) {
                wakeFromSleep = true;
                streamThread.interrupt();
            }
        }
    }

    static void stopAll() {
        synchronized (LOCK) {
            streamEnabled = false;
            sseConnected = false;
            wallboardActive = false;
            streamGen++;
            closeActiveConnLocked();
            interruptStreamThreadLocked();
            syncTickScheduleLocked();
            releaseWifiLockLocked();
        }
    }

    static void httpJson(String rawUrl, String method, String bodyJson, int timeoutMs, HttpCallback cb) {
        final String urlStr = rawUrl != null ? rawUrl.trim() : "";
        final String m = (method != null && !method.trim().isEmpty()) ? method.trim().toUpperCase() : "GET";
        final int effTimeout = Math.max(500, Math.min(60_000, timeoutMs > 0 ? timeoutMs : 5_000));
        if (urlStr.isEmpty()) {
            if (cb != null) cb.onResult(false, 0, "", "Empty URL");
            return;
        }
        HTTP_EXEC.execute(() -> {
            HttpURLConnection conn = null;
            try {
                conn = (HttpURLConnection) new URL(urlStr).openConnection();
                conn.setConnectTimeout(Math.min(effTimeout, 5_000));
                conn.setReadTimeout(effTimeout);
                conn.setUseCaches(false);
                conn.setRequestMethod(m);
                conn.setRequestProperty("Accept", "application/json");
                if ("POST".equals(m) || "PUT".equals(m) || "PATCH".equals(m)) {
                    byte[] payload = (bodyJson != null ? bodyJson : "{}").getBytes(StandardCharsets.UTF_8);
                    conn.setDoOutput(true);
                    conn.setRequestProperty("Content-Type", "application/json; charset=utf-8");
                    conn.setFixedLengthStreamingMode(payload.length);
                    try (OutputStream os = conn.getOutputStream()) {
                        os.write(payload);
                        os.flush();
                    }
                }
                int code = conn.getResponseCode();
                InputStream is = (code >= 200 && code < 400) ? conn.getInputStream() : conn.getErrorStream();
                String respBody = readAllUtf8(is);
                boolean ok = code >= 200 && code < 300;
                if (ok) {
                    WorkoutForegroundService.touchActivityStatic();
                }
                if (cb != null) cb.onResult(ok, code, respBody, ok ? null : ("HTTP " + code));
            } catch (Exception e) {
                if (cb != null) cb.onResult(false, 0, "", e.getMessage() != null ? e.getMessage() : e.getClass().getSimpleName());
            } finally {
                if (conn != null) {
                    try {
                        conn.disconnect();
                    } catch (Exception ignored) {
                    }
                }
            }
        });
    }

    private static void runSseLoop(int myGen) {
        long backoffMs = 1_500L;
        while (isGenActive(myGen)) {
            HttpURLConnection conn = null;
            boolean opened = false;
            try {
                String base;
                String wake;
                long afterId;
                synchronized (LOCK) {
                    if (!streamEnabled || streamGen != myGen) break;
                    base = streamBaseUrl;
                    wake = streamWakeWord;
                    afterId = lastEventId;
                }
                String url = base + "/api/voice/events?wake=" + URLEncoder.encode(wake, "UTF-8")
                        + (afterId > 0L ? "&afterId=" + afterId : "");
                conn = (HttpURLConnection) new URL(url).openConnection();
                conn.setConnectTimeout(4_000);
                conn.setReadTimeout(25_000);
                conn.setUseCaches(false);
                conn.setRequestMethod("GET");
                conn.setRequestProperty("Accept", "text/event-stream");
                conn.setRequestProperty("Cache-Control", "no-cache");

                synchronized (LOCK) {
                    if (!streamEnabled || streamGen != myGen) {
                        conn.disconnect();
                        break;
                    }
                    activeConn = conn;
                }

                int code = conn.getResponseCode();
                if (code >= 200 && code < 300) {
                    opened = true;
                    backoffMs = 1_500L;
                    sseConnected = true;
                    WorkoutForegroundService.touchActivityStatic();
                    WorkoutServicePlugin.deliverRoomSseEvent(true, null, null);

                    try (BufferedReader br = new BufferedReader(
                            new InputStreamReader(conn.getInputStream(), StandardCharsets.UTF_8))) {
                        StringBuilder dataBuf = new StringBuilder();
                        String line;
                        while (isGenActive(myGen) && (line = br.readLine()) != null) {
                            if (line.isEmpty()) {
                                if (dataBuf.length() > 0) {
                                    handleRawSseData(myGen, dataBuf.toString());
                                    dataBuf.setLength(0);
                                }
                            } else if (line.startsWith("data:")) {
                                String part = line.length() > 5 && line.charAt(5) == ' '
                                        ? line.substring(6)
                                        : line.substring(5);
                                if (dataBuf.length() > 0) dataBuf.append('\n');
                                dataBuf.append(part);
                            }
                        }
                        if (dataBuf.length() > 0 && isGenActive(myGen)) {
                            handleRawSseData(myGen, dataBuf.toString());
                        }
                    }
                    if (isGenActive(myGen)) {
                        sseConnected = false;
                        WorkoutServicePlugin.deliverRoomSseEvent(false, null, "Stream closed");
                    }
                } else {
                    sseConnected = false;
                    if (isGenActive(myGen)) {
                        WorkoutServicePlugin.deliverRoomSseEvent(false, null, "HTTP " + code);
                    }
                }
            } catch (Exception e) {
                sseConnected = false;
                if (isGenActive(myGen)) {
                    String msg = e.getMessage() != null ? e.getMessage() : e.getClass().getSimpleName();
                    if (!opened) Log.d(TAG, "SSE connect failed: " + msg);
                    WorkoutServicePlugin.deliverRoomSseEvent(false, null, msg);
                }
            } finally {
                synchronized (LOCK) {
                    if (activeConn == conn) activeConn = null;
                }
                if (conn != null) {
                    try {
                        conn.disconnect();
                    } catch (Exception ignored) {
                    }
                }
            }

            if (!isGenActive(myGen)) break;

            try {
                Thread.sleep(backoffMs);
                backoffMs = Math.min(15_000L, Math.round(backoffMs * 1.8));
            } catch (InterruptedException ie) {
                if (wakeFromSleep && isGenActive(myGen)) {
                    wakeFromSleep = false;
                    backoffMs = 1_500L;
                    continue;
                }
                if (!isGenActive(myGen)) break;
            }
        }
    }

    private static void handleRawSseData(int myGen, String rawJson) {
        String trimmed = rawJson != null ? rawJson.trim() : "";
        if (trimmed.isEmpty() || !isGenActive(myGen)) return;
        try {
            JSONObject obj = new JSONObject(trimmed);
            if ("transcript".equals(obj.optString("type"))) {
                long evId = obj.optLong("id", 0L);
                if (evId > 0L) {
                    synchronized (LOCK) {
                        if (evId > lastEventId) lastEventId = evId;
                    }
                }
            }
        } catch (Exception ignored) {
        }
        WorkoutForegroundService.touchActivityStatic();
        WorkoutServicePlugin.deliverRoomSseEvent(true, trimmed, null);
    }

    private static boolean isGenActive(int myGen) {
        synchronized (LOCK) {
            return streamEnabled && streamGen == myGen;
        }
    }

    private static void closeActiveConnLocked() {
        if (activeConn != null) {
            final HttpURLConnection old = activeConn;
            activeConn = null;
            HTTP_EXEC.execute(() -> {
                try {
                    old.disconnect();
                } catch (Exception ignored) {
                }
            });
        }
    }

    private static void interruptStreamThreadLocked() {
        if (streamThread != null) {
            try {
                streamThread.interrupt();
            } catch (Exception ignored) {
            }
            streamThread = null;
        }
    }

    private static void syncTickScheduleLocked() {
        boolean wantTick = wallboardActive && !WorkoutForegroundService.appVisible;
        if (wantTick) {
            if (tickFuture == null || tickFuture.isCancelled() || tickFuture.isDone()) {
                if (tickExec == null || tickExec.isShutdown()) {
                    tickExec = Executors.newSingleThreadScheduledExecutor(r -> {
                        Thread t = new Thread(r, "ArmoryRelayTick");
                        t.setDaemon(true);
                        return t;
                    });
                }
                tickFuture = tickExec.scheduleAtFixedRate(() -> {
                    if (wallboardActive && !WorkoutForegroundService.appVisible) {
                        WorkoutServicePlugin.deliverRelayTick();
                    }
                }, 1_000L, 1_000L, TimeUnit.MILLISECONDS);
            }
        } else if (tickFuture != null) {
            tickFuture.cancel(false);
            tickFuture = null;
        }
    }

    @SuppressWarnings("deprecation")
    private static void updateWifiLockLocked() {
        boolean want = streamEnabled || wallboardActive;
        if (want) {
            if (wifiLock == null && appCtx != null) {
                try {
                    WifiManager wm = (WifiManager) appCtx.getApplicationContext().getSystemService(Context.WIFI_SERVICE);
                    if (wm != null) {
                        int mode = Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q
                                ? WifiManager.WIFI_MODE_FULL_LOW_LATENCY
                                : WifiManager.WIFI_MODE_FULL_HIGH_PERF;
                        wifiLock = wm.createWifiLock(mode, "armoryfit:roomRelay");
                        wifiLock.setReferenceCounted(false);
                    }
                } catch (Exception ignored) {
                }
            }
            if (wifiLock != null && !wifiLock.isHeld()) {
                try {
                    wifiLock.acquire();
                } catch (Exception ignored) {
                }
            }
        } else {
            releaseWifiLockLocked();
        }
    }

    private static void releaseWifiLockLocked() {
        if (wifiLock != null) {
            try {
                if (wifiLock.isHeld()) wifiLock.release();
            } catch (Exception ignored) {
            }
            wifiLock = null;
        }
    }

    private static String readAllUtf8(InputStream is) {
        if (is == null) return "";
        try (InputStream in = is; ByteArrayOutputStream out = new ByteArrayOutputStream()) {
            byte[] buf = new byte[4_096];
            int n;
            while ((n = in.read(buf)) >= 0) {
                out.write(buf, 0, n);
            }
            return out.toString(StandardCharsets.UTF_8.name());
        } catch (Exception e) {
            return "";
        }
    }
}
