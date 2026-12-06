package com.froriep.armoryfit;

import android.annotation.SuppressLint;
import android.bluetooth.BluetoothGatt;
import android.bluetooth.BluetoothGattCharacteristic;
import android.bluetooth.BluetoothGattService;
import android.bluetooth.BluetoothStatusCodes;
import android.os.Build;
import android.os.Handler;
import android.util.Log;

import com.getcapacitor.Bridge;
import com.getcapacitor.Plugin;
import com.getcapacitor.PluginHandle;

import java.lang.reflect.Field;
import java.nio.charset.StandardCharsets;
import java.util.Map;
import java.util.UUID;

/**
 * Writes ASCII NUS commands directly to the open @capacitor-community/bluetooth-le BluetoothGatt
 * so SmartSpin 2K Auto-ERG transitions fire on time even when Android freezes the WebView.
 */
final class NativeBleBridge {
    private static final String TAG = "ArmoryNativeBle";
    private static final UUID NUS_SERVICE = UUID.fromString("6e400001-b5a3-f393-e0a9-e50e24dcca9e");
    private static final UUID NUS_RX = UUID.fromString("6e400002-b5a3-f393-e0a9-e50e24dcca9e");

    private NativeBleBridge() {}

    static void applySpinErg(Handler handler, String deviceId, int watts) {
        if (handler == null || deviceId == null || deviceId.isEmpty()) return;
        int clamped = Math.max(50, Math.min(800, watts));
        writeWithRetry(handler, deviceId, "SET_MODE:1", 2, () ->
                handler.postDelayed(() ->
                        writeWithRetry(handler, deviceId, "SET_WATTS:" + clamped, 2, null), 65L));
    }

    static void releaseSpinErg(Handler handler, String deviceId) {
        if (handler == null || deviceId == null || deviceId.isEmpty()) return;
        writeWithRetry(handler, deviceId, "SET_MODE:0", 2, () ->
                handler.postDelayed(() ->
                        writeWithRetry(handler, deviceId, "SET_LEVEL:5", 2, null), 65L));
    }

    static void writeWithRetry(Handler handler, String deviceId, String line, int retriesLeft, Runnable onDone) {
        boolean ok = writeNusLine(deviceId, line);
        if (ok || retriesLeft <= 0) {
            if (!ok) Log.w(TAG, "Failed native BLE write after retries: " + line);
            if (onDone != null) onDone.run();
            return;
        }
        handler.postDelayed(() -> writeWithRetry(handler, deviceId, line, retriesLeft - 1, onDone), 85L);
    }

    @SuppressLint("MissingPermission")
    @SuppressWarnings("deprecation")
    static boolean writeNusLine(String deviceId, String line) {
        if (deviceId == null || deviceId.isEmpty() || line == null || line.isEmpty()) return false;
        try {
            BluetoothGatt gatt = findGatt(deviceId);
            if (gatt == null) return false;
            BluetoothGattService svc = gatt.getService(NUS_SERVICE);
            if (svc == null) return false;
            BluetoothGattCharacteristic ch = svc.getCharacteristic(NUS_RX);
            if (ch == null) return false;
            byte[] payload = (line + "\n").getBytes(StandardCharsets.UTF_8);
            int writeType = BluetoothGattCharacteristic.WRITE_TYPE_NO_RESPONSE;
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
                int status = gatt.writeCharacteristic(ch, payload, writeType);
                return status == BluetoothStatusCodes.SUCCESS;
            } else {
                ch.setValue(payload);
                ch.setWriteType(writeType);
                return gatt.writeCharacteristic(ch);
            }
        } catch (Exception e) {
            Log.w(TAG, "writeNusLine error for " + line, e);
            return false;
        }
    }

    private static BluetoothGatt findGatt(String deviceId) {
        Bridge bridge = WorkoutServicePlugin.getBridgeStatic();
        if (bridge == null) return null;
        PluginHandle handle = bridge.getPlugin("BluetoothLe");
        if (handle == null) return null;
        Plugin plugin = handle.getInstance();
        if (plugin == null) return null;
        Object rawMap = readField(plugin, "deviceMap");
        if (!(rawMap instanceof Map<?, ?> map)) return null;
        Object dev = map.get(deviceId);
        if (dev == null) {
            for (Map.Entry<?, ?> entry : map.entrySet()) {
                if (entry.getKey() instanceof String k && k.equalsIgnoreCase(deviceId)) {
                    dev = entry.getValue();
                    break;
                }
            }
        }
        if (dev == null) return null;
        Object gatt = readField(dev, "bluetoothGatt");
        return gatt instanceof BluetoothGatt ? (BluetoothGatt) gatt : null;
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
