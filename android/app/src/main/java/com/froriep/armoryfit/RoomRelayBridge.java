package com.froriep.armoryfit;

import android.content.Context;
import android.net.wifi.WifiManager;
import android.os.Build;
import android.os.SystemClock;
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
import java.util.Locale;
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
    private static final int FAST_HTTP_TIMEOUT_MAX_MS = 8_000;
    private static final ExecutorService FAST_HTTP_EXEC = Executors.newFixedThreadPool(4, r -> {
        Thread t = new Thread(r, "ArmoryFastHttp");
        t.setDaemon(true);
        return t;
    });
    private static final ExecutorService SLOW_HTTP_EXEC = Executors.newFixedThreadPool(4, r -> {
        Thread t = new Thread(r, "ArmorySlowHttp");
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

    static final int DEFAULT_HR_MAX = 186;
    private static boolean wallboardActive = false;
    private static int wallboardHrMax = DEFAULT_HR_MAX;
    private static String cachedStateUrl = "";
    private static String cachedStateJson = null;
    private static long lastJsPushElapsedMs = 0L;
    private static long lastJsPushEpochMs = 0L;
    private static long nativeBackoffUntilMs = 0L;
    private static volatile boolean nativePushBusy = false;
    private static ScheduledExecutorService tickExec;
    private static ScheduledFuture<?> tickFuture;

    private RoomRelayBridge() {}

    static boolean isStreamActive() {
        return streamEnabled || wallboardActive;
    }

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
        setWallboardActive(c, active, wallboardHrMax);
    }

    static void setWallboardActive(Context c, boolean active, int hrMax) {
        synchronized (LOCK) {
            if (c != null) appCtx = c.getApplicationContext();
            if (hrMax > 80) wallboardHrMax = hrMax;
            wallboardActive = active;
            if (!active) {
                cachedStateJson = null;
                nativeBackoffUntilMs = 0L;
            }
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
            cachedStateJson = null;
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
        final int effTimeout = Math.max(500, Math.min(240_000, timeoutMs > 0 ? timeoutMs : 5_000));
        if (urlStr.isEmpty()) {
            if (cb != null) cb.onResult(false, 0, "", "Empty URL");
            return;
        }
        if ("POST".equals(m) && bodyJson != null) {
            observeOutboundWallboardPost(urlStr, bodyJson);
        }
        ExecutorService pool = effTimeout <= FAST_HTTP_TIMEOUT_MAX_MS ? FAST_HTTP_EXEC : SLOW_HTTP_EXEC;
        pool.execute(() -> {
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
                long maxBackoff = (wallboardActive || WorkoutForegroundService.running) ? 3_000L : 15_000L;
                backoffMs = Math.min(maxBackoff, Math.round(backoffMs * 1.8));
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
            FAST_HTTP_EXEC.execute(() -> {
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
                        maybePushNativeWallboardState();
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

    private static void observeOutboundWallboardPost(String urlStr, String bodyJson) {
        if (urlStr.contains("/api/wallboard/sleep")) {
            synchronized (LOCK) {
                cachedStateJson = null;
            }
            return;
        }
        if (!urlStr.contains("/api/wallboard/state") && !urlStr.contains("/api/wallboard/wake")) {
            return;
        }
        try {
            JSONObject req = new JSONObject(bodyJson);
            boolean active = urlStr.contains("/api/wallboard/wake") || req.optBoolean("workoutActive", false);
            JSONObject st = req.optJSONObject("state");
            synchronized (LOCK) {
                if (active && st != null) {
                    cachedStateUrl = urlStr.replace("/api/wallboard/wake", "/api/wallboard/state");
                    cachedStateJson = st.toString();
                    lastJsPushElapsedMs = SystemClock.elapsedRealtime();
                    lastJsPushEpochMs = System.currentTimeMillis();
                    nativeBackoffUntilMs = 0L;
                } else if (!active) {
                    cachedStateJson = null;
                }
            }
        } catch (Exception ignored) {
        }
    }

    private static void maybePushNativeWallboardState() {
        if (nativePushBusy) return;
        final String targetUrl;
        final String baseJson;
        final long jsEpochMs;
        final int hrMax;
        final long nowElapsed = SystemClock.elapsedRealtime();
        synchronized (LOCK) {
            if (!wallboardActive || WorkoutForegroundService.appVisible) return;
            if (cachedStateJson == null || cachedStateUrl.isEmpty()) return;
            if (nowElapsed - lastJsPushElapsedMs < 2_500L) return;
            if (nowElapsed < nativeBackoffUntilMs) return;
            targetUrl = cachedStateUrl;
            baseJson = cachedStateJson;
            jsEpochMs = lastJsPushEpochMs;
            hrMax = wallboardHrMax > 80 ? wallboardHrMax : DEFAULT_HR_MAX;
        }

        final long nowEpochMs = System.currentTimeMillis();
        final String payloadJson;
        try {
            JSONObject patched = buildPatchedWallboardState(
                    baseJson,
                    jsEpochMs,
                    nowEpochMs,
                    hrMax,
                    NativeTelemetryTap.getLiveSnapshot(nowEpochMs),
                    WorkoutForegroundService.getCardioLiveSnapshot(),
                    WorkoutForegroundService.getRestLiveSnapshot()
            );
            JSONObject body = new JSONObject();
            body.put("state", patched);
            body.put("workoutActive", true);
            payloadJson = body.toString();
        } catch (Exception e) {
            return;
        }

        nativePushBusy = true;
        postRawWallboardJson(targetUrl, payloadJson);
    }

    private static void postRawWallboardJson(String urlStr, String payloadJson) {
        FAST_HTTP_EXEC.execute(() -> {
            HttpURLConnection conn = null;
            try {
                conn = (HttpURLConnection) new URL(urlStr).openConnection();
                conn.setConnectTimeout(1_500);
                conn.setReadTimeout(1_500);
                conn.setUseCaches(false);
                conn.setRequestMethod("POST");
                conn.setRequestProperty("Accept", "application/json");
                byte[] payload = payloadJson.getBytes(StandardCharsets.UTF_8);
                conn.setDoOutput(true);
                conn.setRequestProperty("Content-Type", "application/json; charset=utf-8");
                conn.setFixedLengthStreamingMode(payload.length);
                try (OutputStream os = conn.getOutputStream()) {
                    os.write(payload);
                    os.flush();
                }
                int code = conn.getResponseCode();
                if (code >= 200 && code < 300) {
                    WorkoutForegroundService.touchActivityStatic();
                    synchronized (LOCK) {
                        nativeBackoffUntilMs = 0L;
                    }
                } else {
                    synchronized (LOCK) {
                        nativeBackoffUntilMs = SystemClock.elapsedRealtime() + 15_000L;
                    }
                }
            } catch (Exception e) {
                synchronized (LOCK) {
                    nativeBackoffUntilMs = SystemClock.elapsedRealtime() + 15_000L;
                }
            } finally {
                nativePushBusy = false;
                if (conn != null) {
                    try {
                        conn.disconnect();
                    } catch (Exception ignored) {
                    }
                }
            }
        });
    }

    private static JSONObject buildPatchedWallboardState(
            String baseJson,
            long baseEpochMs,
            long nowEpochMs,
            int hrMax,
            NativeTelemetryTap.LiveSnapshot liveSnap,
            WorkoutForegroundService.CardioLiveSnapshot cardioSnap,
            WorkoutForegroundService.RestLiveSnapshot restSnap
    ) throws Exception {
        JSONObject state = new JSONObject(baseJson);
        state.put("ts", nowEpochMs);
        double dtSec = Math.max(0.0, (nowEpochMs - baseEpochMs) / 1000.0);
        String mode = state.optString("mode", "");

        JSONObject hrObj = state.optJSONObject("hr");
        if (hrObj != null) {
            int bpm = liveSnap.hrFresh ? liveSnap.hr : 0;
            double pct = hrMax > 0 && bpm > 0 ? ((double) bpm / hrMax) : 0.0;
            int zone = pct < 0.6 ? 1 : pct < 0.7 ? 2 : pct < 0.8 ? 3 : pct < 0.9 ? 4 : 5;
            int readyLimit = hrObj.optInt("readyLimitBpm", Math.round(hrMax * 0.72f));
            String readiness = "idle";
            if (restSnap != null && restSnap.active && restSnap.remainingSec > 0) {
                readiness = "resting";
            } else if (liveSnap.hrFresh && bpm > 0) {
                readiness = bpm <= readyLimit ? "ready" : "recovering";
            }
            hrObj.put("bpm", bpm);
            hrObj.put("fresh", liveSnap.hrFresh);
            hrObj.put("zone", zone);
            hrObj.put("pctMax", bpm > 0 ? Math.round(pct * 100.0) : 0);
            hrObj.put("drop60", liveSnap.drop60);
            hrObj.put("readiness", readiness);
        }

        if ("cardio".equals(mode)) {
            JSONObject cardio = state.optJSONObject("cardio");
            if (cardio != null) {
                if (cardioSnap != null) {
                    cardio.put("phase", cardioSnap.phase);
                    cardio.put("phaseTone", cardioSnap.phaseTone);
                    cardio.put("phaseColor", cardioSnap.phaseColorHex);
                    cardio.put("repText", cardioSnap.repText);
                    cardio.put("targetText", cardioSnap.targetText);
                    cardio.put("elapsedSec", cardioSnap.elapsedSec);
                    cardio.put("remainingSec", cardioSnap.remainingSec);
                    cardio.put("overviewRight", formatMmSs(cardioSnap.elapsedSec) + " / " + formatMmSs(cardioSnap.totalSec));
                    cardio.put("paused", cardioSnap.complete);
                    cardio.put("nextText", cardioSnap.nextText);
                    if (cardioSnap.watts > 0) {
                        cardio.put("targetWatts", cardioSnap.watts);
                    }
                    if (cardioSnap.openGate) {
                        cardio.put("countdownLabel", "HR RECOVERY");
                        cardio.put("countdownHot", false);
                    } else {
                        boolean hasNext = !"LAST BLOCK".equals(cardioSnap.nextText);
                        cardio.put("countdownLabel", hasNext ? "NEXT TRANSITION" : "WORKOUT ENDS IN");
                        cardio.put("countdownText", formatMmSs(Math.ceil(cardioSnap.segRemainingSec)));
                        cardio.put("countdownHot", cardioSnap.preWarn && !cardioSnap.complete);
                    }
                    JSONObject profile = cardio.optJSONObject("profile");
                    if (profile != null) {
                        profile.put("curIndex", cardioSnap.curIndex);
                        profile.put("headPct", Math.round(cardioSnap.headPct * 100.0) / 100.0);
                    }
                } else if (!cardio.optBoolean("paused", false)) {
                    double nextEl = cardio.optDouble("elapsedSec", 0.0) + dtSec;
                    cardio.put("elapsedSec", nextEl);
                    if ("ELAPSED".equals(cardio.optString("countdownLabel", ""))) {
                        cardio.put("countdownText", formatHmsOrMmSs(nextEl));
                    } else if (!cardio.has("remainingSec") || cardio.isNull("remainingSec")) {
                        cardio.put("countdownText", formatMmSs(nextEl));
                    }
                }
                if (liveSnap.bikeFresh) {
                    if ("treadmill".equals(liveSnap.dev)) {
                        double mph = liveSnap.spdKmhAvg / 1.609344;
                        cardio.put("speedMph", Math.round(mph * 10.0) / 10.0);
                        cardio.put("inclinePct", Math.round(liveSnap.incAvg * 10.0) / 10.0);
                        cardio.put("rpm", Math.round(liveSnap.cadAvg));
                    } else {
                        cardio.put("watts", Math.round(liveSnap.wAvg));
                        cardio.put("rpm", Math.round(liveSnap.cadAvg));
                    }
                }
            }
        } else if ("lift".equals(mode)) {
            JSONObject lift = state.optJSONObject("lift");
            if (lift != null) {
                if (!lift.optBoolean("paused", false) && lift.optBoolean("started", false)) {
                    lift.put("elapsedSec", lift.optDouble("elapsedSec", 0.0) + dtSec);
                    if (lift.has("sinceLastSetSec") && !lift.isNull("sinceLastSetSec")) {
                        lift.put("sinceLastSetSec", lift.optDouble("sinceLastSetSec", 0.0) + dtSec);
                    }
                }
                if (restSnap != null) {
                    JSONObject restObj = lift.optJSONObject("rest");
                    if (restObj == null) {
                        restObj = new JSONObject();
                        lift.put("rest", restObj);
                    }
                    restObj.put("active", restSnap.active);
                    restObj.put("remainingSec", restSnap.remainingSec);
                    restObj.put("totalSec", restSnap.totalSec);
                    restObj.put("label", restSnap.label);
                    restObj.put("over", restSnap.over);
                }
            }
        }
        return state;
    }

    private static String formatMmSs(double sec) {
        long s = Math.max(0L, Math.round(Math.floor(sec)));
        return (s / 60L) + ":" + String.format(Locale.US, "%02d", s % 60L);
    }

    private static String formatHmsOrMmSs(double sec) {
        long s = Math.max(0L, Math.round(Math.floor(sec)));
        if (s >= 3600L) {
            return (s / 3600L) + ":" + String.format(Locale.US, "%02d:%02d", (s % 3600L) / 60L, s % 60L);
        }
        return (s / 60L) + ":" + String.format(Locale.US, "%02d", s % 60L);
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
