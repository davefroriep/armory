package com.froriep.armoryfit;

import android.util.Log;

import com.getcapacitor.Bridge;
import com.getcapacitor.JSArray;
import com.getcapacitor.JSObject;
import com.getcapacitor.Plugin;
import com.getcapacitor.PluginHandle;

import org.json.JSONObject;

import java.lang.reflect.Field;
import java.lang.reflect.InvocationHandler;
import java.lang.reflect.Method;
import java.lang.reflect.Proxy;
import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.HashMap;
import java.util.LinkedHashSet;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.Set;
import java.util.concurrent.ConcurrentHashMap;

/**
 * Taps @capacitor-community/bluetooth-le notification callbacks directly in native Java so Polar H10
 * HR beats and AirBike/Spin/Treadmill telemetry keep recording into a 4-hour ring buffer even when
 * Android freezes or throttles the WebView JS thread.
 */
final class NativeTelemetryTap {
    private static final String TAG = "ArmoryTelemetryTap";
    private static final int MAX_SAMPLES = 14_400; // 4 hours at 1 Hz
    private static final long RSC_STALE_MS = 5_000L;
    private static final long BLE_SILENCE_MS = 12_000L;
    private static final long BLE_SILENCE_COOLDOWN_MS = 15_000L;

    private static final String HR_NOTIFY_KEY =
            "notification|0000180d-0000-1000-8000-00805f9b34fb|00002a37-0000-1000-8000-00805f9b34fb";
    private static final String NUS_NOTIFY_KEY =
            "notification|6e400001-b5a3-f393-e0a9-e50e24dcca9e|6e400003-b5a3-f393-e0a9-e50e24dcca9e";
    private static final String FTMS_TREAD_NOTIFY_KEY =
            "notification|00001826-0000-1000-8000-00805f9b34fb|00002acd-0000-1000-8000-00805f9b34fb";
    private static final String RSC_NOTIFY_KEY =
            "notification|00001814-0000-1000-8000-00805f9b34fb|00002a53-0000-1000-8000-00805f9b34fb";

    private enum Kind { HR, NUS, FTMS_TREAD, RSC }

    private static final class HrEntry {
        final long atMs;
        final int hr;

        HrEntry(long atMs, int hr) {
            this.atMs = atMs;
            this.hr = hr;
        }
    }

    private static final class BikeBucket {
        final long sec;
        String dev;
        double wSum;
        double cadSum;
        double spdSum;
        double incSum;
        int frames;
        double distLast;
        double kcalLast;

        BikeBucket(long sec, String dev) {
            this.sec = sec;
            this.dev = dev;
        }
    }

    static final class LiveSnapshot {
        int hr;
        boolean hrFresh;
        int drop60;
        String dev = "airbike";
        double wAvg;
        double cadAvg;
        double spdKmhAvg;
        double incAvg;
        boolean bikeFresh;
    }

    private static final class DeviceTrack {
        final String deviceId;
        String kind; // "hr" or "bike"
        int devIdentityHash;
        boolean hasRsc;
        long lastPayloadMs;
        long lastSilenceEmitMs;

        DeviceTrack(String deviceId, String kind, int devIdentityHash) {
            this.deviceId = deviceId;
            this.kind = kind;
            this.devIdentityHash = devIdentityHash;
        }
    }

    private static final class SilenceAlert {
        final String deviceId;
        final String kind;
        final long silentMs;

        SilenceAlert(String deviceId, String kind, long silentMs) {
            this.deviceId = deviceId;
            this.kind = kind;
            this.silentMs = silentMs;
        }
    }

    private static final Object DATA_LOCK = new Object();
    private static final List<HrEntry> HR_BUF = new ArrayList<>();
    private static final List<BikeBucket> BIKE_BUF = new ArrayList<>();
    private static final Map<String, StringBuilder> LINE_BUFS = new HashMap<>();
    private static final Map<String, DeviceTrack> DEVICE_TRACKS = new HashMap<>();
    private static volatile int lastRscCad = 0;
    private static volatile long lastRscMs = 0L;
    private static volatile long lastTouchMs = 0L;

    private NativeTelemetryTap() {}

    static void resetSilenceTracking() {
        synchronized (DATA_LOCK) {
            DEVICE_TRACKS.clear();
            LINE_BUFS.clear();
            lastRscCad = 0;
            lastRscMs = 0L;
        }
    }

    @SuppressWarnings("unchecked")
    static void attachAll() {
        long nowMs = System.currentTimeMillis();
        Map<String, Integer> liveGattDevices = new HashMap<>();
        boolean anyRscCallback = false;
        try {
            Bridge bridge = WorkoutServicePlugin.getBridgeStatic();
            if (bridge != null) {
                PluginHandle handle = bridge.getPlugin("BluetoothLe");
                Plugin plugin = handle != null ? handle.getInstance() : null;
                Object rawDeviceMap = plugin != null ? readField(plugin, "deviceMap") : null;
                if (rawDeviceMap instanceof Map<?, ?> devMap && !devMap.isEmpty()) {
                    for (Map.Entry<?, ?> devEntry : devMap.entrySet()) {
                        Object devObj = devEntry.getValue();
                        if (devObj == null) continue;
                        String devKey = String.valueOf(devEntry.getKey());
                        Object gatt = readField(devObj, "bluetoothGatt");
                        int devIdHash = System.identityHashCode(devObj);
                        if (gatt != null) {
                            liveGattDevices.put(devKey, devIdHash);
                        }
                        Object rawCbMap = readField(devObj, "callbackMap");
                        if (!(rawCbMap instanceof ConcurrentHashMap<?, ?>)) continue;
                        ConcurrentHashMap<String, Object> cbMap = (ConcurrentHashMap<String, Object>) rawCbMap;

                        for (Map.Entry<String, Object> cbEntry : cbMap.entrySet()) {
                            String notifyKey = cbEntry.getKey();
                            Object orig = cbEntry.getValue();
                            if (notifyKey == null || orig == null) continue;
                            Kind kind = matchKind(notifyKey);
                            if (kind == null) continue;
                            if (kind == Kind.RSC) anyRscCallback = true;
                            if (Proxy.isProxyClass(orig.getClass())
                                    && Proxy.getInvocationHandler(orig) instanceof TapHandler) {
                                continue;
                            }
                            Class<?>[] ifaces = collectInterfaces(orig.getClass());
                            if (ifaces.length == 0) continue;
                            // Fresh notification registration (initial connect or reconnect): wipe any partial buffer.
                            synchronized (DATA_LOCK) {
                                if (kind == Kind.NUS) LINE_BUFS.remove(devKey);
                                if (kind == Kind.RSC || kind == Kind.FTMS_TREAD) {
                                    lastRscCad = 0;
                                    lastRscMs = 0L;
                                }
                                String trackKind = kind == Kind.HR ? "hr" : "bike";
                                DeviceTrack tr = DEVICE_TRACKS.get(devKey);
                                if (tr == null) {
                                    tr = new DeviceTrack(devKey, trackKind, devIdHash);
                                    DEVICE_TRACKS.put(devKey, tr);
                                } else {
                                    tr.kind = trackKind;
                                    tr.devIdentityHash = devIdHash;
                                }
                                if (kind == Kind.RSC) tr.hasRsc = true;
                            }
                            Object proxy = Proxy.newProxyInstance(
                                    orig.getClass().getClassLoader(),
                                    ifaces,
                                    new TapHandler(devKey, kind, orig)
                            );
                            cbMap.replace(notifyKey, orig, proxy);
                        }
                    }
                }
            }
        } catch (Throwable t) {
            Log.w(TAG, "attachAll failed", t);
        }

        List<SilenceAlert> alerts = null;
        synchronized (DATA_LOCK) {
            // Clear stale RSC cadence if no RSC notification has arrived recently or no RSC callback exists.
            if (!anyRscCallback || (lastRscMs > 0L && nowMs - lastRscMs > RSC_STALE_MS)) {
                lastRscCad = 0;
                if (!anyRscCallback) lastRscMs = 0L;
            }

            // Clear partial NUS line buffers for disconnected or re-instantiated GATT devices.
            LINE_BUFS.entrySet().removeIf(entry -> {
                String dk = entry.getKey();
                Integer liveHash = liveGattDevices.get(dk);
                if (liveHash == null) return true;
                DeviceTrack tr = DEVICE_TRACKS.get(dk);
                return tr != null && tr.devIdentityHash != 0 && tr.devIdentityHash != liveHash;
            });

            List<String> dropTracks = null;
            boolean checkSilence = WorkoutForegroundService.running && !WorkoutForegroundService.appVisible;
            for (DeviceTrack tr : DEVICE_TRACKS.values()) {
                Integer liveHash = liveGattDevices.get(tr.deviceId);
                boolean disconnected = liveHash == null || (tr.devIdentityHash != 0 && tr.devIdentityHash != liveHash);
                if (disconnected) {
                    LINE_BUFS.remove(tr.deviceId);
                    if (tr.hasRsc) {
                        lastRscCad = 0;
                        lastRscMs = 0L;
                    }
                    if (liveHash != null) {
                        tr.devIdentityHash = liveHash;
                    } else if (WorkoutForegroundService.appVisible) {
                        // Clean foreground disconnect: stop tracking so it won't false-alert when later backgrounded.
                        if (dropTracks == null) dropTracks = new ArrayList<>(2);
                        dropTracks.add(tr.deviceId);
                        continue;
                    }
                }
                if (checkSilence
                        && tr.lastPayloadMs > 0L
                        && nowMs - tr.lastPayloadMs >= BLE_SILENCE_MS
                        && nowMs - tr.lastSilenceEmitMs >= BLE_SILENCE_COOLDOWN_MS) {
                    tr.lastSilenceEmitMs = nowMs;
                    LINE_BUFS.remove(tr.deviceId);
                    if ("bike".equals(tr.kind)) {
                        lastRscCad = 0;
                        lastRscMs = 0L;
                    }
                    if (alerts == null) alerts = new ArrayList<>(2);
                    alerts.add(new SilenceAlert(tr.deviceId, tr.kind, nowMs - tr.lastPayloadMs));
                }
            }
            if (dropTracks != null) {
                for (String dk : dropTracks) DEVICE_TRACKS.remove(dk);
            }
        }

        if (alerts != null) {
            for (SilenceAlert alert : alerts) {
                Log.w(TAG, "BLE silence detected in background for " + alert.kind + " (" + alert.deviceId + ", " + alert.silentMs + "ms)");
                WorkoutServicePlugin.emitBleSilence(alert.deviceId, alert.kind, alert.silentMs);
            }
        }
    }

    private static Kind matchKind(String notifyKey) {
        String lower = notifyKey.toLowerCase(Locale.US);
        if (!lower.startsWith("notification|")) return null;
        if (lower.equals(HR_NOTIFY_KEY)) return Kind.HR;
        if (lower.equals(NUS_NOTIFY_KEY)) return Kind.NUS;
        if (lower.equals(FTMS_TREAD_NOTIFY_KEY)) return Kind.FTMS_TREAD;
        if (lower.equals(RSC_NOTIFY_KEY)) return Kind.RSC;
        return null;
    }

    private static Class<?>[] collectInterfaces(Class<?> cls) {
        Set<Class<?>> set = new LinkedHashSet<>();
        for (Class<?> c = cls; c != null; c = c.getSuperclass()) {
            for (Class<?> iface : c.getInterfaces()) {
                set.add(iface);
            }
        }
        return set.toArray(new Class<?>[0]);
    }

    private static final class TapHandler implements InvocationHandler {
        private final String devKey;
        private final Kind kind;
        private final Object orig;
        private volatile Method getValueMethod;

        TapHandler(String devKey, Kind kind, Object orig) {
            this.devKey = devKey;
            this.kind = kind;
            this.orig = orig;
        }

        @Override
        public Object invoke(Object proxy, Method method, Object[] args) throws Throwable {
            if (method.getDeclaringClass() == Object.class) {
                String name = method.getName();
                if ("equals".equals(name)) return proxy == (args != null && args.length > 0 ? args[0] : null);
                if ("hashCode".equals(name)) return System.identityHashCode(proxy);
                if ("toString".equals(name)) return orig.toString();
            }
            if ("invoke".equals(method.getName()) && args != null && args.length == 1 && args[0] != null) {
                try {
                    Method m = getValueMethod;
                    if (m == null) {
                        m = args[0].getClass().getMethod("getValue");
                        m.setAccessible(true);
                        getValueMethod = m;
                    }
                    Object valObj = m.invoke(args[0]);
                    if (valObj instanceof String hex && !hex.isEmpty()) {
                        byte[] bytes = hexToBytes(hex);
                        if (bytes != null && bytes.length > 0) {
                            onPayload(devKey, kind, bytes, System.currentTimeMillis());
                        }
                    }
                } catch (Throwable ignored) {
                }
            }
            return method.invoke(orig, args);
        }
    }

    private static void onPayload(String devKey, Kind kind, byte[] bytes, long nowMs) {
        if (nowMs - lastTouchMs >= 30_000L) {
            lastTouchMs = nowMs;
            WorkoutForegroundService.touchActivityStatic();
        }
        synchronized (DATA_LOCK) {
            String trackKind = kind == Kind.HR ? "hr" : "bike";
            DeviceTrack tr = DEVICE_TRACKS.get(devKey);
            if (tr == null) {
                tr = new DeviceTrack(devKey, trackKind, 0);
                DEVICE_TRACKS.put(devKey, tr);
            } else {
                tr.kind = trackKind;
            }
            if (kind == Kind.RSC) tr.hasRsc = true;
            tr.lastPayloadMs = nowMs;
            tr.lastSilenceEmitMs = 0L;
        }
        switch (kind) {
            case HR -> {
                if (bytes.length < 2) return;
                int flags = bytes[0] & 0xFF;
                int hr;
                if ((flags & 0x01) != 0) {
                    if (bytes.length < 3) return;
                    hr = (bytes[1] & 0xFF) | ((bytes[2] & 0xFF) << 8);
                } else {
                    hr = bytes[1] & 0xFF;
                }
                if (hr > 0 && hr < 250) {
                    synchronized (DATA_LOCK) {
                        HR_BUF.add(new HrEntry(nowMs, hr));
                        if (HR_BUF.size() > MAX_SAMPLES) {
                            HR_BUF.subList(0, MAX_SAMPLES / 4).clear();
                        }
                    }
                }
            }
            case NUS -> {
                String chunk = new String(bytes, StandardCharsets.UTF_8);
                List<String> lines = null;
                synchronized (DATA_LOCK) {
                    StringBuilder sb = LINE_BUFS.get(devKey);
                    if (sb == null) {
                        sb = new StringBuilder(256);
                        LINE_BUFS.put(devKey, sb);
                    }
                    sb.append(chunk);
                    if (sb.length() > 8192) sb.setLength(0);
                    int nl;
                    while ((nl = sb.indexOf("\n")) >= 0) {
                        String line = sb.substring(0, nl).trim();
                        sb.delete(0, nl + 1);
                        if (!line.isEmpty()) {
                            if (lines == null) lines = new ArrayList<>(2);
                            lines.add(line);
                        }
                    }
                }
                if (lines != null) {
                    for (String line : lines) {
                        parseAndRecordNusLine(line, nowMs);
                    }
                }
            }
            case FTMS_TREAD -> {
                if (bytes.length < 2) return;
                int flags = (bytes[0] & 0xFF) | ((bytes[1] & 0xFF) << 8);
                int off = 2;
                double spdKmh = 0.0;
                if ((flags & 0x0001) == 0) {
                    if (off + 2 > bytes.length) return;
                    int rawSpd = (bytes[off] & 0xFF) | ((bytes[off + 1] & 0xFF) << 8);
                    spdKmh = rawSpd / 100.0;
                    off += 2;
                }
                if ((flags & 0x0002) != 0) off += 2;
                if ((flags & 0x0004) != 0) off += 3;
                double inclinePct = 0.0;
                if ((flags & 0x0008) != 0 && off + 4 <= bytes.length) {
                    short rawInc = (short) ((bytes[off] & 0xFF) | ((bytes[off + 1] & 0xFF) << 8));
                    inclinePct = rawInc / 10.0;
                }
                int cad = (lastRscMs > 0L && nowMs - lastRscMs <= RSC_STALE_MS) ? lastRscCad : 0;
                if (cad == 0 && lastRscCad != 0) lastRscCad = 0;
                synchronized (DATA_LOCK) {
                    BikeBucket b = getOrCreateBucketLocked(nowMs / 1000L, "treadmill");
                    b.spdSum += spdKmh;
                    b.incSum += inclinePct;
                    b.cadSum += cad;
                    b.frames++;
                }
            }
            case RSC -> {
                if (bytes.length >= 4) {
                    lastRscCad = bytes[3] & 0xFF;
                    lastRscMs = nowMs;
                }
            }
        }
    }

    private static void parseAndRecordNusLine(String line, long nowMs) {
        try {
            JSONObject o = new JSONObject(line);
            if (!o.has("w") || !o.has("cad")) return;
            double w = o.optDouble("w", Double.NaN);
            double cad = o.optDouble("cad", Double.NaN);
            if (Double.isNaN(w) || Double.isNaN(cad)) return;
            String devRaw = o.optString("dev", "airbike");
            if (!"airbike".equals(devRaw) && !"spin".equals(devRaw)) return;
            double dist = o.optDouble("dist", 0.0);
            double kcal = o.optDouble("kcal", 0.0);
            double spd = "spin".equals(devRaw) ? 0.0 : o.optDouble("spd", 0.0);
            if (Double.isNaN(dist)) dist = 0.0;
            if (Double.isNaN(kcal)) kcal = 0.0;
            if (Double.isNaN(spd)) spd = 0.0;

            synchronized (DATA_LOCK) {
                BikeBucket b = getOrCreateBucketLocked(nowMs / 1000L, devRaw);
                b.wSum += w;
                b.cadSum += cad;
                b.spdSum += spd;
                b.distLast = dist;
                b.kcalLast = kcal;
                b.frames++;
            }
        } catch (Exception ignored) {
        }
    }

    private static BikeBucket getOrCreateBucketLocked(long sec, String dev) {
        int n = BIKE_BUF.size();
        if (n > 0) {
            BikeBucket tail = BIKE_BUF.get(n - 1);
            if (tail.sec == sec) {
                tail.dev = dev;
                return tail;
            }
            if (sec < tail.sec) {
                for (int i = n - 2; i >= Math.max(0, n - 8); i--) {
                    BikeBucket prev = BIKE_BUF.get(i);
                    if (prev.sec == sec) {
                        prev.dev = dev;
                        return prev;
                    }
                    if (prev.sec < sec) break;
                }
            }
        }
        BikeBucket b = new BikeBucket(sec, dev);
        BIKE_BUF.add(b);
        if (BIKE_BUF.size() > MAX_SAMPLES) {
            BIKE_BUF.subList(0, MAX_SAMPLES / 4).clear();
        }
        return b;
    }

    static JSObject drainSince(long sinceMs) {
        long cutoffMs = Math.max(0L, sinceMs - 2000L);
        long cutoffSec = cutoffMs / 1000L;
        JSArray hrArr = new JSArray();
        JSArray bikeArr = new JSArray();
        synchronized (DATA_LOCK) {
            for (int i = 0; i < HR_BUF.size(); i++) {
                HrEntry e = HR_BUF.get(i);
                if (e.atMs >= cutoffMs) {
                    JSArray pair = new JSArray();
                    pair.put(e.atMs);
                    pair.put(e.hr);
                    hrArr.put(pair);
                }
            }
            for (int i = 0; i < BIKE_BUF.size(); i++) {
                BikeBucket b = BIKE_BUF.get(i);
                if (b.sec >= cutoffSec && b.frames > 0) {
                    try {
                        JSArray tuple = new JSArray();
                        tuple.put(b.sec * 1000L);
                        tuple.put(b.dev);
                        tuple.put(b.wSum / b.frames);
                        tuple.put(b.cadSum / b.frames);
                        tuple.put(b.spdSum / b.frames);
                        tuple.put(b.incSum / b.frames);
                        tuple.put(b.distLast);
                        tuple.put(b.kcalLast);
                        bikeArr.put(tuple);
                    } catch (Exception ignored) {
                    }
                }
            }
        }
        JSObject out = new JSObject();
        out.put("hr", hrArr);
        out.put("bike", bikeArr);
        return out;
    }

    static LiveSnapshot getLiveSnapshot(long nowMs) {
        LiveSnapshot snap = new LiveSnapshot();
        long nowSec = nowMs / 1000L;
        synchronized (DATA_LOCK) {
            int hn = HR_BUF.size();
            if (hn > 0) {
                HrEntry tail = HR_BUF.get(hn - 1);
                if (nowMs - tail.atMs < 5000L && tail.hr > 0) {
                    snap.hr = tail.hr;
                    snap.hrFresh = true;
                }
                long cutoff60 = nowMs - 60_000L;
                int peak = snap.hr;
                for (int i = hn - 1; i >= 0; i--) {
                    HrEntry e = HR_BUF.get(i);
                    if (e.atMs < cutoff60) break;
                    if (e.hr > peak) peak = e.hr;
                }
                if (snap.hrFresh && peak > snap.hr) {
                    snap.drop60 = peak - snap.hr;
                }
            }

            int bn = BIKE_BUF.size();
            if (bn > 0) {
                BikeBucket tail = BIKE_BUF.get(bn - 1);
                snap.dev = tail.dev != null ? tail.dev : "airbike";
                if (nowSec - tail.sec <= 4L && tail.frames > 0) {
                    snap.bikeFresh = true;
                    long minSec = nowSec - 2L;
                    double wSum = 0;
                    double cadSum = 0;
                    double spdSum = 0;
                    double incSum = 0;
                    int frames = 0;
                    for (int i = bn - 1; i >= 0; i--) {
                        BikeBucket b = BIKE_BUF.get(i);
                        if (b.sec < minSec) break;
                        if (b.frames > 0) {
                            wSum += b.wSum;
                            cadSum += b.cadSum;
                            spdSum += b.spdSum;
                            incSum += b.incSum;
                            frames += b.frames;
                        }
                    }
                    if (frames > 0) {
                        snap.wAvg = wSum / frames;
                        snap.cadAvg = cadSum / frames;
                        snap.spdKmhAvg = spdSum / frames;
                        snap.incAvg = incSum / frames;
                    }
                }
            }
        }
        return snap;
    }

    private static byte[] hexToBytes(String hex) {
        int len = hex.length();
        if ((len & 1) != 0) return null;
        byte[] out = new byte[len / 2];
        for (int i = 0; i < out.length; i++) {
            int hi = Character.digit(hex.charAt(i * 2), 16);
            int lo = Character.digit(hex.charAt(i * 2 + 1), 16);
            if (hi < 0 || lo < 0) return null;
            out[i] = (byte) ((hi << 4) | lo);
        }
        return out;
    }

    private static Object readField(Object target, String name) {
        Class<?> cls = target.getClass();
        while (cls != null) {
            try {
                Field f = cls.getDeclaredField(name);
                f.setAccessible(true);
                return f.get(target);
            } catch (NoSuchFieldException ignored) {
                cls = cls.getSuperclass();
            } catch (Exception e) {
                return null;
            }
        }
        return null;
    }
}
