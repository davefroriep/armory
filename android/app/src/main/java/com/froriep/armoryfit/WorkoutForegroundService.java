package com.froriep.armoryfit;

import android.Manifest;
import android.annotation.SuppressLint;
import android.app.Service;
import android.content.Intent;
import android.content.pm.PackageManager;
import android.content.pm.ServiceInfo;
import android.net.wifi.WifiManager;
import android.os.Build;
import android.os.Handler;
import android.os.IBinder;
import android.os.Looper;
import android.os.PowerManager;
import android.os.SystemClock;
import android.util.Log;

import androidx.core.app.NotificationManagerCompat;
import androidx.core.content.ContextCompat;

import org.json.JSONArray;
import org.json.JSONObject;

import java.util.ArrayList;
import java.util.List;
import java.util.Locale;

/**
 * Keeps BLE, heart rate and the rest/cardio timers alive when Armory Fit is minimized or the screen is off.
 * Uses Android's native chronometer for smooth 1s workout/rest/cardio tray clocks, schedules exact
 * chimes + Spin Auto-ERG writes + heads-up transitions, and displays floating overlays when minimized.
 */
public class WorkoutForegroundService extends Service {
    static final String ACTION_START_WORKOUT = "com.froriep.armoryfit.START_WORKOUT";
    static final String ACTION_UPDATE_WORKOUT = "com.froriep.armoryfit.UPDATE_WORKOUT";
    static final String ACTION_STOP_WORKOUT = "com.froriep.armoryfit.STOP_WORKOUT";
    static final String ACTION_REST_SET = "com.froriep.armoryfit.REST_SET";
    static final String ACTION_REST_ADJUST = "com.froriep.armoryfit.REST_ADJUST";
    static final String ACTION_REST_CLEAR = "com.froriep.armoryfit.REST_CLEAR";
    static final String ACTION_REST_SKIP = "com.froriep.armoryfit.REST_SKIP";
    static final String ACTION_CARDIO_SET = "com.froriep.armoryfit.CARDIO_SET";
    static final String ACTION_CARDIO_CLEAR = "com.froriep.armoryfit.CARDIO_CLEAR";
    static final String ACTION_APP_VISIBILITY = "com.froriep.armoryfit.APP_VISIBILITY";
    static final String ACTION_REPROMOTE_FGS = "com.froriep.armoryfit.REPROMOTE_FGS";

    private static final String TAG = "ArmoryWorkoutSvc";
    private static final long STALE_WATCHDOG_MS = 8L * 60L * 60L * 1000L;
    private static final long WATCHDOG_POLL_MS = 5L * 60L * 1000L;
    private static final long TELEMETRY_TAP_MS = 3_000L;
    private static final long EARLY_FIRE_TOLERANCE_MS = 40L;

    static volatile boolean appVisible = true;
    static volatile boolean running = false;
    private static volatile WorkoutForegroundService activeInstance;

    private static final class CardioSeg {
        int index;
        String kind;
        String label;
        String tag;
        String targetText;
        long startMs;
        long endMs;
        int watts;
        double rpm;
        double mph;
        double incline;
        boolean allOut;
        boolean openGate;
        boolean hasRampUp;
        boolean rampUp;
        int color;
    }

    static final class CardioLiveSnapshot {
        int curIndex;
        double elapsedSec;
        double totalSec;
        double remainingSec;
        double segRemainingSec;
        String phase;
        String phaseTone;
        String phaseColorHex;
        String repText;
        String targetText;
        int watts;
        String nextText;
        boolean preWarn;
        boolean openGate;
        boolean complete;
        double headPct;
    }

    static final class RestLiveSnapshot {
        boolean active;
        int remainingSec;
        int totalSec;
        String label;
        boolean over;
    }

    private final Handler handler = new Handler(Looper.getMainLooper());
    private PowerManager.WakeLock wakeLock;
    private WifiManager.WifiLock wifiLock;
    private RestOverlay overlay;
    private CardioOverlay cardioOverlay;

    private boolean workoutActive = false;
    private int currentFgsType = 0;
    private long lastActivityElapsedMs = 0L;
    private String workoutTitle = "Armory Fit";
    private String workoutText = "Workout active";
    private long workoutStartEpochMs = 0L;

    private boolean restActive = false;
    private long restEndElapsedMs = 0L;
    private long restEndEpochMs = 0L;
    private int restTotalSec = 90;
    private String restLabel = "";
    private boolean restSound = true;
    private float restVolume = 0.8f;
    private boolean restFired = false;

    private boolean cardioActive = false;
    private String cardioTitle = "Cardio";
    private String cardioEquipment = "airbike";
    private String cardioSpinDeviceId = "";
    private String cardioTreadTargetUrl = "";
    private boolean cardioSound = true;
    private float cardioVolume = 0.8f;
    private int cardioWarnSec = 5;
    private long cardioBaseElapsedRealtimeMs = 0L;
    private final List<CardioSeg> cardioSegs = new ArrayList<>();
    private CardioOverlay.GaugeConfig cardioGaugeCfg = new CardioOverlay.GaugeConfig();
    private int cardioLastNotifiedIdx = -1;
    private int cardioWarnedIdx = -1;
    private int cardioPreRampedIdx = -1;
    private boolean cardioCompleteFired = false;
    private long cardioTransitionFlashUntilMs = 0L;

    private final Runnable fireRestRunnable = new Runnable() {
        @Override
        public void run() {
            if (!restActive || restFired) return;
            long rem = restEndElapsedMs - SystemClock.elapsedRealtime();
            if (rem > 40L) {
                handler.postDelayed(this, rem);
                return;
            }
            restFired = true;
            if (restSound) WorkoutChime.playCached(WorkoutForegroundService.this, restVolume);
            WorkoutChime.vibrateRestDone(WorkoutForegroundService.this);
            WorkoutServicePlugin.emitRestSync("fired", rem, restTotalSec);
            notifySafe(WorkoutNotif.buildRest(
                    WorkoutForegroundService.this, restLabel, workoutText, restEndEpochMs, rem, true, true));
            updateOverlay();
        }
    };

    private final Runnable cardioEventRunnable = new Runnable() {
        @Override
        public void run() {
            if (!cardioActive) return;
            evaluateCardioSchedule(true);
        }
    };

    private final Runnable overlayTickRunnable = new Runnable() {
        @Override
        public void run() {
            if (appVisible || (!restActive && !cardioActive)) return;
            long periodMs = updateOverlay();
            handler.postDelayed(this, periodMs);
        }
    };

    private final Runnable watchdogRunnable = new Runnable() {
        @Override
        public void run() {
            if (!workoutActive && !restActive && !cardioActive) return;
            long idleMs = SystemClock.elapsedRealtime() - lastActivityElapsedMs;
            if (workoutActive && !restActive && !cardioActive && !appVisible && lastActivityElapsedMs > 0L && idleMs > STALE_WATCHDOG_MS) {
                Log.w(TAG, "Stopping abandoned workout service after " + (idleMs / 1000L) + "s idle");
                workoutActive = false;
                stopServiceCleanly();
                return;
            }
            handler.postDelayed(this, WATCHDOG_POLL_MS);
        }
    };

    private final Runnable telemetryTapRunnable = new Runnable() {
        @Override
        public void run() {
            if (!workoutActive && !restActive && !cardioActive) return;
            NativeTelemetryTap.attachAll();
            handler.postDelayed(this, TELEMETRY_TAP_MS);
        }
    };

    @Override
    public void onCreate() {
        super.onCreate();
        activeInstance = this;
        running = true;
        WorkoutNotif.ensureChannel(this);
        overlay = new RestOverlay(this, new RestOverlay.Actions() {
            @Override
            public void onAdjust(int deltaSec) {
                adjustRest(deltaSec, true);
            }

            @Override
            public void onSkip() {
                clearRest(true);
            }
        });
        cardioOverlay = new CardioOverlay(this);
    }

    @Override
    public int onStartCommand(Intent intent, int flags, int startId) {
        String action = intent != null ? intent.getAction() : ACTION_START_WORKOUT;
        if (action == null) action = ACTION_START_WORKOUT;

        switch (action) {
            case ACTION_START_WORKOUT: {
                workoutActive = true;
                touchActivity();
                String t = intent != null ? intent.getStringExtra("title") : null;
                String x = intent != null ? intent.getStringExtra("text") : null;
                long sm = intent != null ? intent.getLongExtra("startMs", 0L) : 0L;
                if (t != null) workoutTitle = t;
                if (x != null) workoutText = x;
                workoutStartEpochMs = Math.max(0L, sm);
                ensureWakeLock();
                promoteForeground();
                WorkoutServicePlugin.syncKeepScreenOnFromService(true);
                scheduleWatchdog();
                NativeTelemetryTap.attachAll();
                scheduleTelemetryTap();
                break;
            }
            case ACTION_UPDATE_WORKOUT: {
                touchActivity();
                String t = intent != null ? intent.getStringExtra("title") : null;
                String x = intent != null ? intent.getStringExtra("text") : null;
                if (t != null) workoutTitle = t;
                if (x != null) workoutText = x;
                if (intent != null && intent.hasExtra("startMs")) {
                    workoutStartEpochMs = Math.max(0L, intent.getLongExtra("startMs", 0L));
                }
                repromoteIfNeeded();
                if (restActive) {
                    long rem = restEndElapsedMs - SystemClock.elapsedRealtime();
                    notifySafe(WorkoutNotif.buildRest(this, restLabel, workoutText, restEndEpochMs, rem, restFired, false));
                } else if (!cardioActive) {
                    notifySafe(WorkoutNotif.build(this, workoutTitle, workoutText, workoutStartEpochMs));
                }
                break;
            }
            case ACTION_STOP_WORKOUT: {
                workoutActive = false;
                workoutStartEpochMs = 0L;
                clearCardioState();
                WorkoutServicePlugin.syncKeepScreenOnFromService(restActive);
                if (!restActive) {
                    stopServiceCleanly();
                }
                if (!appVisible) {
                    com.getcapacitor.Bridge bridge = WorkoutServicePlugin.getBridgeStatic();
                    ArmoryWebView.allowBackgroundSleepIfIdle(bridge != null ? bridge.getWebView() : null);
                }
                break;
            }
            case ACTION_REST_SET: {
                touchActivity();
                long remMs = intent != null ? intent.getLongExtra("remainingMs", 90_000L) : 90_000L;
                restTotalSec = Math.max(5, intent != null ? intent.getIntExtra("totalSec", 90) : 90);
                restLabel = intent != null && intent.getStringExtra("label") != null ? intent.getStringExtra("label") : "";
                restSound = intent == null || intent.getBooleanExtra("sound", true);
                restVolume = intent != null ? intent.getFloatExtra("volume", 0.8f) : 0.8f;
                restActive = true;
                restEndElapsedMs = SystemClock.elapsedRealtime() + remMs;
                restEndEpochMs = System.currentTimeMillis() + remMs;
                restFired = remMs <= 0L;
                ensureWakeLock();
                promoteForeground();
                scheduleWatchdog();
                NativeTelemetryTap.attachAll();
                scheduleTelemetryTap();
                scheduleRestAlarm(remMs);
                notifySafe(WorkoutNotif.buildRest(this, restLabel, workoutText, restEndEpochMs, remMs, restFired, false));
                syncOverlayLoop();
                break;
            }
            case ACTION_REST_ADJUST: {
                touchActivity();
                int delta = intent != null ? intent.getIntExtra("deltaSec", 0) : 0;
                if (restActive && delta != 0) adjustRest(delta, true);
                break;
            }
            case ACTION_REST_CLEAR: {
                clearRest(false);
                break;
            }
            case ACTION_REST_SKIP: {
                clearRest(true);
                break;
            }
            case ACTION_CARDIO_SET: {
                touchActivity();
                String json = intent != null ? intent.getStringExtra("scheduleJson") : null;
                applyCardioScheduleJson(json);
                break;
            }
            case ACTION_CARDIO_CLEAR: {
                clearCardio();
                break;
            }
            case ACTION_APP_VISIBILITY: {
                if (appVisible) repromoteIfNeeded();
                syncOverlayLoop();
                break;
            }
            case ACTION_REPROMOTE_FGS: {
                if (workoutActive || restActive || cardioActive) {
                    promoteForeground();
                }
                break;
            }
        }
        return START_NOT_STICKY;
    }

    private void scheduleRestAlarm(long remMs) {
        handler.removeCallbacks(fireRestRunnable);
        if (!restFired && remMs > 0L) {
            handler.postDelayed(fireRestRunnable, remMs);
        }
    }

    private void syncOverlayLoop() {
        handler.removeCallbacks(overlayTickRunnable);
        if (!appVisible && (restActive || cardioActive)) {
            long periodMs = updateOverlay();
            handler.postDelayed(overlayTickRunnable, periodMs);
        } else {
            if (overlay != null) overlay.hide();
            if (cardioOverlay != null) cardioOverlay.hide();
        }
    }

    private long updateOverlay() {
        if (appVisible) {
            if (overlay != null) overlay.hide();
            if (cardioOverlay != null) cardioOverlay.hide();
            return 1000L;
        }
        if (restActive) {
            if (cardioOverlay != null) cardioOverlay.hide();
            overlay.showOrUpdate(restLabel, restEndElapsedMs - SystemClock.elapsedRealtime(), restFired);
            return 1000L;
        }
        if (cardioActive && !cardioSegs.isEmpty()) {
            if (overlay != null) overlay.hide();
            long now = SystemClock.elapsedRealtime();
            long elapsedMs = Math.max(0L, now - cardioBaseElapsedRealtimeMs);
            CardioSeg last = cardioSegs.get(cardioSegs.size() - 1);
            if (cardioCompleteFired || elapsedMs >= last.endMs - EARLY_FIRE_TOLERANCE_MS) {
                cardioOverlay.showOrUpdate(last.label, last.color, 0L, last.targetText, "", "", false, false, false, true, null, 0);
                return 1000L;
            }
            int curPos = findCardioSegPosition(elapsedMs);
            CardioSeg cur = cardioSegs.get(curPos);
            CardioSeg next = (curPos + 1 < cardioSegs.size()) ? cardioSegs.get(curPos + 1) : null;
            long remMs = Math.max(0L, cur.endMs - elapsedMs);
            long segDurMs = cur.endMs - cur.startMs;
            boolean preWarn = cardioWarnSec > 0
                    && !cur.openGate
                    && segDurMs >= (cardioWarnSec + 3L) * 1000L
                    && remMs <= cardioWarnSec * 1000L;
            boolean justChanged = !preWarn && now < cardioTransitionFlashUntilMs;
            NativeTelemetryTap.LiveSnapshot snap = NativeTelemetryTap.getLiveSnapshot(System.currentTimeMillis());
            double liveMph = snap.spdKmhAvg / 1.609344;
            CardioOverlay.GaugeState gauge = CardioOverlay.computeGauge(
                    cur.kind,
                    cur.rpm,
                    cur.watts,
                    cur.mph,
                    cur.allOut,
                    next != null,
                    next != null ? next.kind : null,
                    next != null ? next.rpm : -1.0,
                    next != null ? next.watts : -1,
                    next != null ? next.mph : -1.0,
                    next != null && next.allOut,
                    cur.hasRampUp,
                    cur.rampUp,
                    cardioGaugeCfg,
                    preWarn,
                    false,
                    snap.bikeFresh,
                    snap.cadAvg,
                    snap.wAvg,
                    liveMph
            );
            cardioOverlay.showOrUpdate(
                    cur.label,
                    cur.color,
                    remMs,
                    cur.targetText,
                    next != null ? next.label : "",
                    next != null ? next.targetText : "",
                    preWarn,
                    justChanged,
                    cur.openGate,
                    false,
                    gauge,
                    snap.hrFresh ? snap.hr : 0
            );
            return 250L;
        }
        if (overlay != null) overlay.hide();
        if (cardioOverlay != null) cardioOverlay.hide();
        return 1000L;
    }

    private void applyCardioScheduleJson(String rawJson) {
        if (rawJson == null || rawJson.isEmpty()) {
            clearCardio();
            return;
        }
        try {
            JSONObject root = new JSONObject(rawJson);
            JSONArray arr = root.optJSONArray("segments");
            if (arr == null || arr.length() == 0) {
                clearCardio();
                return;
            }
            List<CardioSeg> parsed = new ArrayList<>(arr.length());
            for (int i = 0; i < arr.length(); i++) {
                JSONObject o = arr.optJSONObject(i);
                if (o == null) continue;
                CardioSeg seg = new CardioSeg();
                seg.index = o.optInt("index", i);
                seg.kind = o.optString("kind", "steady");
                seg.label = o.optString("label", "ACTIVE");
                seg.tag = o.optString("tag", "");
                seg.targetText = o.optString("targetText", "");
                seg.startMs = o.optLong("startMs", 0L);
                seg.endMs = o.optLong("endMs", seg.startMs + 1000L);
                seg.watts = o.optInt("watts", -1);
                seg.rpm = o.optDouble("rpm", -1.0);
                seg.mph = o.optDouble("mph", -1.0);
                seg.incline = o.optDouble("incline", -1.0);
                seg.allOut = o.optBoolean("allOut", false);
                seg.openGate = o.optBoolean("openGate", false);
                if (o.has("rampUp") && !o.isNull("rampUp")) {
                    seg.hasRampUp = true;
                    seg.rampUp = o.optBoolean("rampUp", false);
                }
                seg.color = (int) o.optLong("color", 0xFF1E9BFFL);
                parsed.add(seg);
            }
            if (parsed.isEmpty()) {
                clearCardio();
                return;
            }
            CardioOverlay.GaugeConfig parsedGaugeCfg = new CardioOverlay.GaugeConfig();
            double cw = root.optDouble("corridorWatts", CardioOverlay.CORRIDOR_WATTS);
            double cr = root.optDouble("corridorRpm", CardioOverlay.CORRIDOR_RPM);
            double cm = root.optDouble("corridorMph", CardioOverlay.CORRIDOR_MPH);
            double ow = root.optDouble("overshootWatts", CardioOverlay.OVERSHOOT_WATTS);
            double om = root.optDouble("overshootMph", CardioOverlay.OVERSHOOT_MPH);
            double or = root.optDouble("overshootRpm", CardioOverlay.OVERSHOOT_RPM);
            double slc = root.optDouble("spinLowCadence", CardioOverlay.SPIN_LOW_CADENCE);
            if (!Double.isNaN(cw) && cw > 0.0) parsedGaugeCfg.corridorWatts = cw;
            if (!Double.isNaN(cr) && cr > 0.0) parsedGaugeCfg.corridorRpm = cr;
            if (!Double.isNaN(cm) && cm > 0.0) parsedGaugeCfg.corridorMph = cm;
            if (!Double.isNaN(ow) && ow > 0.0) parsedGaugeCfg.overshootWatts = ow;
            if (!Double.isNaN(om) && om > 0.0) parsedGaugeCfg.overshootMph = om;
            if (!Double.isNaN(or) && or > 0.0) parsedGaugeCfg.overshootRpm = or;
            if (!Double.isNaN(slc) && slc > 0.0) parsedGaugeCfg.spinLowCadence = slc;
            synchronized (cardioSegs) {
                cardioGaugeCfg = parsedGaugeCfg;
                cardioTitle = root.optString("title", workoutTitle);
                cardioEquipment = root.optString("equipment", "airbike");
                cardioSpinDeviceId = root.optString("spinDeviceId", "");
                cardioTreadTargetUrl = root.optString("treadTargetUrl", "").trim().replaceAll("/+$", "");
                cardioSound = root.optBoolean("sound", true);
                cardioVolume = (float) root.optDouble("volume", 0.8);
                cardioWarnSec = Math.max(0, root.optInt("warnSec", 5));
                long elapsedMs = Math.max(0L, root.optLong("elapsedMs", 0L));
                cardioBaseElapsedRealtimeMs = SystemClock.elapsedRealtime() - elapsedMs;
                cardioSegs.clear();
                cardioSegs.addAll(parsed);
                cardioActive = true;
                cardioPreRampedIdx = -1;
                cardioCompleteFired = false;
                cardioTransitionFlashUntilMs = 0L;

                CardioSeg last = cardioSegs.get(cardioSegs.size() - 1);
                if (elapsedMs >= last.endMs - EARLY_FIRE_TOLERANCE_MS) {
                    cardioLastNotifiedIdx = last.index;
                    cardioWarnedIdx = last.index;
                    cardioCompleteFired = true;
                } else {
                    int pos = findCardioSegPosition(elapsedMs);
                    CardioSeg cur = cardioSegs.get(pos);
                    cardioLastNotifiedIdx = cur.index;
                    long warnMs = cardioWarnSec * 1000L;
                    long segDurMs = cur.endMs - cur.startMs;
                    boolean alreadyInWarn = cardioWarnSec > 0
                            && !cur.openGate
                            && segDurMs >= (cardioWarnSec + 3L) * 1000L
                            && elapsedMs >= (cur.endMs - warnMs - EARLY_FIRE_TOLERANCE_MS);
                    cardioWarnedIdx = alreadyInWarn ? cur.index : -1;
                    if (alreadyInWarn && "treadmill".equals(cardioEquipment) && !cardioTreadTargetUrl.isEmpty()
                            && pos + 1 < cardioSegs.size()) {
                        CardioSeg nextSeg = cardioSegs.get(pos + 1);
                        if (nextSeg.mph > 0.4 && nextSeg.mph > cur.mph + 0.05) {
                            cardioPreRampedIdx = nextSeg.index;
                        }
                    }
                }
            }

            ensureWakeLock();
            promoteForeground();
            scheduleWatchdog();
            NativeTelemetryTap.attachAll();
            scheduleTelemetryTap();
            evaluateCardioSchedule(false);
            syncOverlayLoop();
        } catch (Exception e) {
            Log.w(TAG, "applyCardioScheduleJson failed", e);
        }
    }

    private int findCardioSegPosition(long elapsedMs) {
        for (int i = 0; i < cardioSegs.size(); i++) {
            if (elapsedMs < cardioSegs.get(i).endMs - EARLY_FIRE_TOLERANCE_MS) {
                return i;
            }
        }
        return cardioSegs.size() - 1;
    }

    private void evaluateCardioSchedule(boolean allowAlerts) {
        handler.removeCallbacks(cardioEventRunnable);
        if (!cardioActive || cardioSegs.isEmpty()) return;

        long now = SystemClock.elapsedRealtime();
        long elapsedMs = Math.max(0L, now - cardioBaseElapsedRealtimeMs);
        CardioSeg last = cardioSegs.get(cardioSegs.size() - 1);

        if (elapsedMs >= last.endMs - EARLY_FIRE_TOLERANCE_MS) {
            if (!cardioCompleteFired) {
                cardioCompleteFired = true;
                touchActivity();
                if (allowAlerts && !appVisible) {
                    if ("spin".equals(cardioEquipment)) {
                        NativeBleBridge.releaseSpinErg(handler, cardioSpinDeviceId);
                    } else if ("treadmill".equals(cardioEquipment) && !cardioTreadTargetUrl.isEmpty()) {
                        RoomRelayBridge.httpJson(cardioTreadTargetUrl + "/api/target?clear=1", "POST", "{}", 2500, null);
                    }
                    if (cardioSound) {
                        WorkoutChime.playNamedCached(this, "end", cardioVolume);
                    }
                    WorkoutChime.vibratePattern(this, new long[] {0L, 300L, 100L, 300L, 100L, 300L});
                    notifySafe(buildCardioNotification(last, null, 0L, false, true, true));
                    updateOverlay();
                    WorkoutServicePlugin.emitCardioSync("complete", last.index, -1, true);
                } else {
                    notifySafe(buildCardioNotification(last, null, 0L, false, true, false));
                }
            }
            return;
        }

        int pos = findCardioSegPosition(elapsedMs);
        CardioSeg cur = cardioSegs.get(pos);
        CardioSeg next = (pos + 1 < cardioSegs.size()) ? cardioSegs.get(pos + 1) : null;
        long remMs = Math.max(0L, cur.endMs - elapsedMs);

        if (cur.index != cardioLastNotifiedIdx) {
            cardioLastNotifiedIdx = cur.index;
            cardioTransitionFlashUntilMs = now + 3000L;
            touchActivity();
            if (allowAlerts && !appVisible) {
                if ("spin".equals(cardioEquipment)) {
                    if (cur.watts > 0) {
                        NativeBleBridge.applySpinErg(handler, cardioSpinDeviceId, cur.watts);
                    } else {
                        NativeBleBridge.releaseSpinErg(handler, cardioSpinDeviceId);
                    }
                } else if ("treadmill".equals(cardioEquipment) && !cardioTreadTargetUrl.isEmpty() && cur.mph > 0.4) {
                    if (cardioPreRampedIdx == cur.index) {
                        cardioPreRampedIdx = -1;
                    } else {
                        String targetUrl = String.format(Locale.US, "%s/api/target?mph=%.1f", cardioTreadTargetUrl, cur.mph);
                        if (cur.incline >= 0.0) {
                            targetUrl = String.format(Locale.US, "%s&incline=%.1f", targetUrl, cur.incline);
                        }
                        RoomRelayBridge.httpJson(targetUrl, "POST", "{}", 2500, null);
                    }
                }
                boolean isEaseDown = "rest".equals(cur.kind) || "float".equals(cur.kind) || "cooldown".equals(cur.kind);
                if (cardioSound) {
                    WorkoutChime.playNamedCached(this, isEaseDown ? "chime_down" : "chime", cardioVolume);
                }
                WorkoutChime.vibratePattern(
                        this,
                        isEaseDown ? new long[] {0L, 120L, 70L, 120L} : new long[] {0L, 220L, 80L, 220L}
                );
                notifySafe(buildCardioNotification(cur, next, remMs, false, false, true));
                updateOverlay();
                WorkoutServicePlugin.emitCardioSync("transition", cur.index, cur.watts, true);
            } else {
                notifySafe(buildCardioNotification(cur, next, remMs, false, false, false));
            }
        }

        long segDurMs = cur.endMs - cur.startMs;
        long warnMs = cardioWarnSec * 1000L;
        boolean canPreWarn = cardioWarnSec > 0 && !cur.openGate && segDurMs >= (cardioWarnSec + 3L) * 1000L;
        long warnAtMs = cur.endMs - warnMs;

        if (canPreWarn && cardioWarnedIdx != cur.index && elapsedMs >= warnAtMs - EARLY_FIRE_TOLERANCE_MS) {
            cardioWarnedIdx = cur.index;
            touchActivity();
            if (allowAlerts && !appVisible) {
                if ("treadmill".equals(cardioEquipment)
                        && !cardioTreadTargetUrl.isEmpty()
                        && next != null
                        && next.mph > 0.4
                        && next.mph > cur.mph + 0.05
                        && cardioPreRampedIdx != next.index) {
                    cardioPreRampedIdx = next.index;
                    String targetUrl = String.format(Locale.US, "%s/api/target?mph=%.1f", cardioTreadTargetUrl, next.mph);
                    if (next.incline >= 0.0) {
                        targetUrl = String.format(Locale.US, "%s&incline=%.1f", targetUrl, next.incline);
                    }
                    RoomRelayBridge.httpJson(targetUrl, "POST", "{}", 2500, null);
                    WorkoutServicePlugin.emitCardioSync("preramp", next.index, -1, true);
                }
                if (cardioSound) {
                    WorkoutChime.playNamedCached(this, "warn", cardioVolume);
                }
                WorkoutChime.vibratePattern(this, new long[] {0L, 70L, 50L, 70L});
                notifySafe(buildCardioNotification(cur, next, remMs, true, false, true));
                updateOverlay();
            }
        } else if (!allowAlerts && !restActive) {
            boolean inPreWarn = canPreWarn && elapsedMs >= warnAtMs - EARLY_FIRE_TOLERANCE_MS;
            notifySafe(buildCardioNotification(cur, next, remMs, inPreWarn, false, false));
        }

        long nextDelayMs;
        if (canPreWarn && cardioWarnedIdx != cur.index && elapsedMs < warnAtMs - EARLY_FIRE_TOLERANCE_MS) {
            nextDelayMs = warnAtMs - elapsedMs;
        } else {
            nextDelayMs = cur.endMs - elapsedMs;
        }
        handler.postDelayed(cardioEventRunnable, Math.max(20L, nextDelayMs));
    }

    private android.app.Notification buildCardioNotification(
            CardioSeg cur,
            CardioSeg next,
            long remMs,
            boolean preWarn,
            boolean complete,
            boolean alertPop
    ) {
        String nextSummary = "";
        if (next != null) {
            nextSummary = next.label + (next.targetText != null && !next.targetText.isEmpty() ? " (" + next.targetText + ")" : "");
        }
        long endEpochMs = System.currentTimeMillis() + Math.max(0L, remMs);
        return WorkoutNotif.buildCardio(
                this,
                cardioTitle,
                cur.label,
                cur.targetText,
                nextSummary,
                endEpochMs,
                remMs,
                cur.color,
                preWarn,
                complete,
                cur.openGate,
                alertPop
        );
    }

    private void clearCardioState() {
        synchronized (cardioSegs) {
            cardioActive = false;
            cardioTreadTargetUrl = "";
            cardioSegs.clear();
            cardioLastNotifiedIdx = -1;
            cardioWarnedIdx = -1;
            cardioPreRampedIdx = -1;
            cardioCompleteFired = false;
            cardioTransitionFlashUntilMs = 0L;
        }
        handler.removeCallbacks(cardioEventRunnable);
        if (cardioOverlay != null) cardioOverlay.hide();
    }

    static CardioLiveSnapshot getCardioLiveSnapshot() {
        WorkoutForegroundService svc = activeInstance;
        if (svc == null) return null;
        return svc.snapshotCardio();
    }

    static RestLiveSnapshot getRestLiveSnapshot() {
        WorkoutForegroundService svc = activeInstance;
        if (svc == null) return null;
        return svc.snapshotRest();
    }

    private CardioLiveSnapshot snapshotCardio() {
        synchronized (cardioSegs) {
            if (!cardioActive || cardioSegs.isEmpty()) return null;
            long now = SystemClock.elapsedRealtime();
            long elapsedMs = Math.max(0L, now - cardioBaseElapsedRealtimeMs);
            CardioSeg last = cardioSegs.get(cardioSegs.size() - 1);
            double totalSec = last.endMs / 1000.0;
            boolean complete = cardioCompleteFired || elapsedMs >= last.endMs - EARLY_FIRE_TOLERANCE_MS;

            CardioLiveSnapshot s = new CardioLiveSnapshot();
            if (complete) {
                s.curIndex = last.index;
                s.elapsedSec = totalSec;
                s.totalSec = totalSec;
                s.remainingSec = 0;
                s.segRemainingSec = 0;
                s.phase = last.label;
                s.phaseTone = "done";
                s.phaseColorHex = String.format(Locale.US, "#%06x", last.color & 0xFFFFFF);
                s.repText = last.tag != null ? last.tag : "";
                s.targetText = last.targetText != null ? last.targetText : "";
                s.watts = last.watts;
                s.nextText = "LAST BLOCK";
                s.preWarn = false;
                s.openGate = false;
                s.complete = true;
                s.headPct = 100.0;
                return s;
            }

            int pos = findCardioSegPosition(elapsedMs);
            CardioSeg cur = cardioSegs.get(pos);
            CardioSeg next = (pos + 1 < cardioSegs.size()) ? cardioSegs.get(pos + 1) : null;
            long remMs = Math.max(0L, cur.endMs - elapsedMs);
            long segDurMs = cur.endMs - cur.startMs;

            s.curIndex = cur.index;
            s.elapsedSec = elapsedMs / 1000.0;
            s.totalSec = totalSec;
            s.remainingSec = Math.max(0.0, (last.endMs - elapsedMs) / 1000.0);
            s.segRemainingSec = remMs / 1000.0;
            s.phase = cur.label;
            s.phaseTone = mapPhaseTone(cur.kind);
            s.phaseColorHex = String.format(Locale.US, "#%06x", cur.color & 0xFFFFFF);
            s.repText = cur.tag != null ? cur.tag : "";
            s.targetText = cur.targetText != null ? cur.targetText : "";
            s.watts = cur.watts;
            s.nextText = next != null
                    ? ("NEXT: " + next.label + (next.targetText != null && !next.targetText.isEmpty() ? " · " + next.targetText : ""))
                    : "LAST BLOCK";
            s.preWarn = cardioWarnSec > 0
                    && !cur.openGate
                    && segDurMs >= (cardioWarnSec + 3L) * 1000L
                    && remMs <= cardioWarnSec * 1000L;
            s.openGate = cur.openGate;
            s.complete = false;
            s.headPct = totalSec > 0 ? Math.min(100.0, Math.max(0.0, (s.elapsedSec / totalSec) * 100.0)) : 0.0;
            return s;
        }
    }

    private static String mapPhaseTone(String kind) {
        if ("work".equals(kind) || "steady".equals(kind)) return "work";
        if ("rest".equals(kind)) return "rest";
        if ("float".equals(kind)) return "float";
        if ("cooldown".equals(kind)) return "cool";
        return "warm";
    }

    private RestLiveSnapshot snapshotRest() {
        RestLiveSnapshot r = new RestLiveSnapshot();
        if (!restActive) {
            r.active = false;
            r.remainingSec = 0;
            r.totalSec = 0;
            r.label = "";
            r.over = false;
            return r;
        }
        long remMs = restEndElapsedMs - SystemClock.elapsedRealtime();
        r.active = true;
        r.remainingSec = (int) Math.round(remMs / 1000.0);
        r.totalSec = restTotalSec;
        r.label = restLabel != null ? restLabel : "";
        r.over = remMs <= 0L;
        return r;
    }

    private void clearCardio() {
        clearCardioState();
        syncOverlayLoop();
        if (restActive) {
            long rem = restEndElapsedMs - SystemClock.elapsedRealtime();
            notifySafe(WorkoutNotif.buildRest(this, restLabel, workoutText, restEndEpochMs, rem, restFired, false));
        } else if (workoutActive) {
            notifySafe(WorkoutNotif.build(this, workoutTitle, workoutText, workoutStartEpochMs));
        } else {
            stopServiceCleanly();
        }
    }

    private void adjustRest(int deltaSec, boolean emit) {
        if (!restActive) return;
        restEndElapsedMs += deltaSec * 1000L;
        restEndEpochMs += deltaSec * 1000L;
        restTotalSec = Math.max(5, restTotalSec + deltaSec);
        long rem = restEndElapsedMs - SystemClock.elapsedRealtime();
        restFired = rem <= 0L;
        scheduleRestAlarm(rem);
        notifySafe(WorkoutNotif.buildRest(this, restLabel, workoutText, restEndEpochMs, rem, restFired, false));
        updateOverlay();
        if (emit) WorkoutServicePlugin.emitRestSync("adjust", rem, restTotalSec);
    }

    private void clearRest(boolean emit) {
        restActive = false;
        restEndElapsedMs = 0L;
        restFired = false;
        handler.removeCallbacks(fireRestRunnable);
        if (overlay != null) overlay.hide();
        if (emit) WorkoutServicePlugin.emitRestSync("clear", 0L, 0);
        syncOverlayLoop();
        if (cardioActive && !cardioSegs.isEmpty()) {
            evaluateCardioSchedule(false);
        } else if (workoutActive) {
            notifySafe(WorkoutNotif.build(this, workoutTitle, workoutText, workoutStartEpochMs));
        } else {
            stopServiceCleanly();
        }
    }

    private void touchActivity() {
        lastActivityElapsedMs = SystemClock.elapsedRealtime();
    }

    static void touchActivityStatic() {
        WorkoutForegroundService svc = activeInstance;
        if (svc != null) svc.touchActivity();
    }

    private void scheduleWatchdog() {
        handler.removeCallbacks(watchdogRunnable);
        if (workoutActive || restActive || cardioActive) {
            handler.postDelayed(watchdogRunnable, WATCHDOG_POLL_MS);
        }
    }

    private void scheduleTelemetryTap() {
        handler.removeCallbacks(telemetryTapRunnable);
        if (workoutActive || restActive || cardioActive) {
            handler.postDelayed(telemetryTapRunnable, TELEMETRY_TAP_MS);
        }
    }

    private void stopServiceCleanly() {
        currentFgsType = 0;
        NativeTelemetryTap.resetSilenceTracking();
        handler.removeCallbacks(watchdogRunnable);
        handler.removeCallbacks(telemetryTapRunnable);
        handler.removeCallbacks(cardioEventRunnable);
        handler.removeCallbacks(overlayTickRunnable);
        if (overlay != null) overlay.hide();
        if (cardioOverlay != null) cardioOverlay.hide();
        if (wakeLock != null && wakeLock.isHeld()) wakeLock.release();
        wakeLock = null;
        if (wifiLock != null && wifiLock.isHeld()) wifiLock.release();
        wifiLock = null;
        WorkoutServicePlugin.syncKeepScreenOnFromService(false);
        stopForeground(true);
        stopSelf();
    }

    private boolean hasBluetoothConnectPermission() {
        return Build.VERSION.SDK_INT < Build.VERSION_CODES.S
                || ContextCompat.checkSelfPermission(this, Manifest.permission.BLUETOOTH_CONNECT)
                        == PackageManager.PERMISSION_GRANTED;
    }

    private boolean hasLocationPermission() {
        return ContextCompat.checkSelfPermission(this, Manifest.permission.ACCESS_FINE_LOCATION)
                == PackageManager.PERMISSION_GRANTED
                || ContextCompat.checkSelfPermission(this, Manifest.permission.ACCESS_COARSE_LOCATION)
                        == PackageManager.PERMISSION_GRANTED;
    }

    private void repromoteIfNeeded() {
        if (Build.VERSION.SDK_INT < 29 || (!workoutActive && !restActive && !cardioActive)) return;
        boolean wantBt = hasBluetoothConnectPermission();
        boolean wantLoc = hasLocationPermission();
        boolean missingBt = wantBt && (currentFgsType & ServiceInfo.FOREGROUND_SERVICE_TYPE_CONNECTED_DEVICE) == 0;
        boolean missingLoc = wantLoc && (currentFgsType & ServiceInfo.FOREGROUND_SERVICE_TYPE_LOCATION) == 0;
        if (missingBt || missingLoc) {
            promoteForeground();
        }
    }

    private void promoteForeground() {
        android.app.Notification n;
        if (restActive) {
            long rem = restEndElapsedMs - SystemClock.elapsedRealtime();
            n = WorkoutNotif.buildRest(this, restLabel, workoutText, restEndEpochMs, rem, restFired, false);
        } else if (cardioActive && !cardioSegs.isEmpty()) {
            long elapsedMs = Math.max(0L, SystemClock.elapsedRealtime() - cardioBaseElapsedRealtimeMs);
            CardioSeg last = cardioSegs.get(cardioSegs.size() - 1);
            if (cardioCompleteFired || elapsedMs >= last.endMs - EARLY_FIRE_TOLERANCE_MS) {
                n = buildCardioNotification(last, null, 0L, false, true, false);
            } else {
                int pos = findCardioSegPosition(elapsedMs);
                CardioSeg cur = cardioSegs.get(pos);
                CardioSeg next = (pos + 1 < cardioSegs.size()) ? cardioSegs.get(pos + 1) : null;
                long remMs = Math.max(0L, cur.endMs - elapsedMs);
                n = buildCardioNotification(cur, next, remMs, false, false, false);
            }
        } else {
            n = WorkoutNotif.build(this, workoutTitle, workoutText, workoutStartEpochMs);
        }
        try {
            boolean hasBt = hasBluetoothConnectPermission();
            // Outdoor ruck/run GPS keeps running with the screen off only if the service also holds the
            // `location` type. Only claim it when location permission is actually granted (Android 14+ throws otherwise).
            boolean hasLoc = Build.VERSION.SDK_INT >= 29 && hasLocationPermission();
            int fgsType = 0;
            if (hasBt) fgsType |= ServiceInfo.FOREGROUND_SERVICE_TYPE_CONNECTED_DEVICE;
            if (hasLoc) fgsType |= ServiceInfo.FOREGROUND_SERVICE_TYPE_LOCATION;
            if (fgsType == 0 && Build.VERSION.SDK_INT >= Build.VERSION_CODES.UPSIDE_DOWN_CAKE) {
                fgsType = ServiceInfo.FOREGROUND_SERVICE_TYPE_SPECIAL_USE;
            }
            if (Build.VERSION.SDK_INT >= 29 && fgsType != 0) {
                try {
                    startForeground(WorkoutNotif.ID, n, fgsType);
                    currentFgsType = fgsType;
                } catch (SecurityException se) {
                    if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.UPSIDE_DOWN_CAKE
                            && fgsType != ServiceInfo.FOREGROUND_SERVICE_TYPE_SPECIAL_USE) {
                        Log.w(TAG, "promoteForeground retrying with SPECIAL_USE fallback", se);
                        startForeground(WorkoutNotif.ID, n, ServiceInfo.FOREGROUND_SERVICE_TYPE_SPECIAL_USE);
                        currentFgsType = ServiceInfo.FOREGROUND_SERVICE_TYPE_SPECIAL_USE;
                    } else {
                        throw se;
                    }
                }
            } else {
                startForeground(WorkoutNotif.ID, n);
                currentFgsType = 0;
            }
        } catch (Exception e) {
            Log.w(TAG, "promoteForeground failed", e);
            WorkoutServicePlugin.emitServiceError(
                    "promoteForeground",
                    e.getMessage() != null ? e.getMessage() : e.getClass().getSimpleName()
            );
            notifySafe(n);
            workoutActive = false;
            restActive = false;
            cardioActive = false;
            currentFgsType = 0;
            stopServiceCleanly();
        }
    }

    @SuppressLint("MissingPermission")
    private void notifySafe(android.app.Notification n) {
        try {
            NotificationManagerCompat.from(this).notify(WorkoutNotif.ID, n);
        } catch (SecurityException ignored) {
        }
    }

    private void ensureWakeLock() {
        if (wakeLock == null) {
            PowerManager pm = (PowerManager) getSystemService(POWER_SERVICE);
            if (pm != null) {
                wakeLock = pm.newWakeLock(PowerManager.PARTIAL_WAKE_LOCK, "armoryfit:workout");
                wakeLock.setReferenceCounted(false);
            }
        }
        if (wakeLock != null && !wakeLock.isHeld()) {
            wakeLock.acquire(8L * 60L * 60L * 1000L);
        }
        if (wifiLock == null) {
            WifiManager wm = (WifiManager) getApplicationContext().getSystemService(WIFI_SERVICE);
            if (wm != null) {
                int mode = Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q
                        ? WifiManager.WIFI_MODE_FULL_LOW_LATENCY
                        : WifiManager.WIFI_MODE_FULL_HIGH_PERF;
                wifiLock = wm.createWifiLock(mode, "armoryfit:wifi");
                wifiLock.setReferenceCounted(false);
            }
        }
        if (wifiLock != null && !wifiLock.isHeld()) {
            wifiLock.acquire();
        }
    }

    @Override
    public void onDestroy() {
        if (activeInstance == this) activeInstance = null;
        running = false;
        currentFgsType = 0;
        NativeTelemetryTap.resetSilenceTracking();
        restActive = false;
        cardioActive = false;
        workoutActive = false;
        WorkoutServicePlugin.syncKeepScreenOnFromService(false);
        WorkoutMetronome.release();
        if (!appVisible) {
            VoiceSpeaker.shutdown(this);
        }
        handler.removeCallbacks(fireRestRunnable);
        handler.removeCallbacks(cardioEventRunnable);
        handler.removeCallbacks(overlayTickRunnable);
        handler.removeCallbacks(watchdogRunnable);
        handler.removeCallbacks(telemetryTapRunnable);
        if (overlay != null) overlay.hide();
        if (cardioOverlay != null) cardioOverlay.hide();
        if (wakeLock != null && wakeLock.isHeld()) wakeLock.release();
        wakeLock = null;
        if (wifiLock != null && wifiLock.isHeld()) wifiLock.release();
        wifiLock = null;
        stopForeground(true);
        super.onDestroy();
    }

    @Override
    public IBinder onBind(Intent intent) {
        return null;
    }
}
