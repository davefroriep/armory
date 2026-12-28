package com.froriep.armorywallboard;

import android.app.PendingIntent;
import android.content.BroadcastReceiver;
import android.content.Context;
import android.content.Intent;
import android.content.IntentFilter;
import android.hardware.usb.UsbConstants;
import android.hardware.usb.UsbDevice;
import android.hardware.usb.UsbDeviceConnection;
import android.hardware.usb.UsbEndpoint;
import android.hardware.usb.UsbInterface;
import android.hardware.usb.UsbManager;
import android.hardware.usb.UsbRequest;
import android.os.Handler;
import android.os.Looper;
import android.os.SystemClock;
import android.util.Log;
import android.view.InputDevice;
import android.view.KeyCharacterMap;
import android.view.KeyEvent;

import java.nio.ByteBuffer;
import java.util.Arrays;
import java.util.HashSet;
import java.util.Map;
import java.util.Set;

/**
 * Reads standard USB HID Boot Keyboard reports directly from Interface 0 (class=3,
 * subclass=1, protocol=1) via official Android UsbManager, leaving Interface 1 (Mouse /
 * Consumer media keys) untouched in Android's native hardware cursor driver.
 *
 * This bypasses Toshiba Fire OS's PhoneWindowManager hijack of KEYCODE_NUMPAD_0..9 and
 * KEYCODE_NUMPAD_SUBTRACT (Live TV channel overlay) cleanly at the app layer so every
 * numpad key types directly into Wallboard.
 */
final class UsbHidKeyboardReader {
    private static final String TAG = "ArmoryUsbHid";
    private static final String ACTION_USB_PERMISSION = "com.froriep.armorywallboard.USB_PERMISSION";

    private static final int HID_SUBCLASS_BOOT = 1;
    private static final int HID_PROTOCOL_KEYBOARD = 1;
    private static final long REPEAT_DELAY_MS = 400L;
    private static final long REPEAT_INTERVAL_MS = 65L;

    interface KeyListener {
        void onUsbKeyEvent(KeyEvent event);
    }

    private final Context appCtx;
    private final UsbManager usbManager;
    private final KeyListener listener;
    private final Handler mainHandler = new Handler(Looper.getMainLooper());
    private final Set<String> permissionRequested = new HashSet<>();

    private volatile boolean activityActive = false;
    private volatile boolean readerRunning = false;
    private boolean receiverRegistered = false;

    private UsbDevice activeDevice;
    private UsbInterface activeInterface;
    private UsbDeviceConnection activeConnection;
    private UsbRequest activeRequest;
    private Thread readerThread;

    private int prevModifiers = 0;
    private final int[] prevUsages = new int[6];
    private boolean capsLockOn = false;
    private int repeatUsage = 0;
    private int repeatKeyCode = KeyEvent.KEYCODE_UNKNOWN;
    private int repeatMeta = 0;
    private long repeatDownTime = 0L;
    private int repeatCount = 0;

    private final Runnable repeatTask = new Runnable() {
        @Override
        public void run() {
            if (!activityActive || !readerRunning || repeatKeyCode == KeyEvent.KEYCODE_UNKNOWN) {
                return;
            }
            repeatCount++;
            long now = SystemClock.uptimeMillis();
            dispatchToListener(new KeyEvent(
                    repeatDownTime,
                    now,
                    KeyEvent.ACTION_DOWN,
                    repeatKeyCode,
                    repeatCount,
                    repeatMeta,
                    KeyCharacterMap.VIRTUAL_KEYBOARD,
                    0,
                    0,
                    InputDevice.SOURCE_KEYBOARD));
            mainHandler.postDelayed(this, REPEAT_INTERVAL_MS);
        }
    };

    private final BroadcastReceiver usbReceiver = new BroadcastReceiver() {
        @Override
        public void onReceive(Context context, Intent intent) {
            if (intent == null) return;
            String action = intent.getAction();
            UsbDevice dev = intent.getParcelableExtra(UsbManager.EXTRA_DEVICE);
            if (ACTION_USB_PERMISSION.equals(action)) {
                boolean granted = intent.getBooleanExtra(UsbManager.EXTRA_PERMISSION_GRANTED, false);
                Log.i(TAG, "USB permission result granted=" + granted
                        + " dev=" + (dev != null ? dev.getDeviceName() : "null"));
                if (granted && dev != null) {
                    openKeyboardDevice(dev);
                }
            } else if (UsbManager.ACTION_USB_DEVICE_ATTACHED.equals(action)) {
                if (dev != null) {
                    permissionRequested.remove(dev.getDeviceName());
                    tryAttachDevice(dev);
                }
            } else if (UsbManager.ACTION_USB_DEVICE_DETACHED.equals(action)) {
                if (dev != null) {
                    permissionRequested.remove(dev.getDeviceName());
                    if (activeDevice != null && dev.getDeviceName().equals(activeDevice.getDeviceName())) {
                        Log.i(TAG, "USB keyboard detached: " + dev.getDeviceName());
                        closeConnection();
                    }
                }
            }
        }
    };

    UsbHidKeyboardReader(Context context, KeyListener listener) {
        this.appCtx = context.getApplicationContext();
        this.usbManager = (UsbManager) appCtx.getSystemService(Context.USB_SERVICE);
        this.listener = listener;
    }

    void start() {
        if (usbManager == null) return;
        if (!receiverRegistered) {
            IntentFilter f = new IntentFilter();
            f.addAction(ACTION_USB_PERMISSION);
            f.addAction(UsbManager.ACTION_USB_DEVICE_ATTACHED);
            f.addAction(UsbManager.ACTION_USB_DEVICE_DETACHED);
            appCtx.registerReceiver(usbReceiver, f);
            receiverRegistered = true;
        }
        scanAndAttach();
    }

    void setActivityActive(boolean active) {
        this.activityActive = active;
        if (!active) {
            cancelRepeat();
        } else {
            scanAndAttach();
        }
    }

    void onDeviceAttachedIntent(UsbDevice dev) {
        if (dev != null) {
            permissionRequested.remove(dev.getDeviceName());
            tryAttachDevice(dev);
        } else {
            scanAndAttach();
        }
    }

    void stop() {
        activityActive = false;
        cancelRepeat();
        closeConnection();
        if (receiverRegistered) {
            try {
                appCtx.unregisterReceiver(usbReceiver);
            } catch (Exception ignored) {
            }
            receiverRegistered = false;
        }
    }

    private void scanAndAttach() {
        if (usbManager == null) return;
        if (readerRunning && activeDevice != null && activeConnection != null) {
            return;
        }
        Map<String, UsbDevice> devices = usbManager.getDeviceList();
        if (devices == null || devices.isEmpty()) return;
        for (UsbDevice dev : devices.values()) {
            if (findKeyboardInterface(dev) != null) {
                tryAttachDevice(dev);
                return;
            }
        }
    }

    private void tryAttachDevice(UsbDevice dev) {
        if (usbManager == null || dev == null) return;
        if (findKeyboardInterface(dev) == null) return;
        if (readerRunning && activeDevice != null && dev.getDeviceName().equals(activeDevice.getDeviceName())) {
            return;
        }
        if (usbManager.hasPermission(dev)) {
            openKeyboardDevice(dev);
            return;
        }
        String name = dev.getDeviceName();
        if (permissionRequested.contains(name)) {
            return;
        }
        permissionRequested.add(name);
        Log.i(TAG, "Requesting USB permission for keyboard " + name
                + " vid=" + dev.getVendorId() + " pid=" + dev.getProductId());
        try {
            PendingIntent pi = PendingIntent.getBroadcast(appCtx, 0, new Intent(ACTION_USB_PERMISSION), 0);
            usbManager.requestPermission(dev, pi);
        } catch (Exception e) {
            Log.w(TAG, "requestPermission failed: " + e.getMessage());
        }
    }

    private static UsbInterface findKeyboardInterface(UsbDevice dev) {
        if (dev == null) return null;
        int count = dev.getInterfaceCount();
        for (int i = 0; i < count; i++) {
            UsbInterface intf = dev.getInterface(i);
            if (intf.getInterfaceClass() == UsbConstants.USB_CLASS_HID
                    && intf.getInterfaceSubclass() == HID_SUBCLASS_BOOT
                    && intf.getInterfaceProtocol() == HID_PROTOCOL_KEYBOARD) {
                if (findInterruptInEndpoint(intf) != null) {
                    return intf;
                }
            }
        }
        return null;
    }

    private static UsbEndpoint findInterruptInEndpoint(UsbInterface intf) {
        if (intf == null) return null;
        int count = intf.getEndpointCount();
        for (int i = 0; i < count; i++) {
            UsbEndpoint ep = intf.getEndpoint(i);
            if (ep.getType() == UsbConstants.USB_ENDPOINT_XFER_INT
                    && ep.getDirection() == UsbConstants.USB_DIR_IN) {
                return ep;
            }
        }
        return null;
    }

    private synchronized void openKeyboardDevice(UsbDevice dev) {
        closeConnection();
        UsbInterface intf = findKeyboardInterface(dev);
        UsbEndpoint ep = findInterruptInEndpoint(intf);
        if (intf == null || ep == null) {
            Log.w(TAG, "No HID Boot Keyboard interface/endpoint on " + dev.getDeviceName());
            return;
        }
        UsbDeviceConnection conn = usbManager.openDevice(dev);
        if (conn == null) {
            Log.w(TAG, "openDevice returned null for " + dev.getDeviceName());
            return;
        }
        if (!conn.claimInterface(intf, true)) {
            Log.w(TAG, "claimInterface(force=true) failed on iface " + intf.getId());
            conn.close();
            return;
        }
        // Keep native Report Protocol (1) intact! Sending SET_PROTOCOL(0) (Boot Protocol)
        // on Logitech Nano Receiver (046d:c534) flips the shared transceiver protocol and
        // corrupts Interface 1's 12-bit mouse reports in Linux usbhid. Interface 0 already
        // sends standard 8-byte keyboard reports in Report Protocol.
        int protoRc = conn.controlTransfer(0x21, 0x0B, 1, intf.getId(), null, 0, 500);

        activeDevice = dev;
        activeInterface = intf;
        activeConnection = conn;
        prevModifiers = 0;
        Arrays.fill(prevUsages, 0);
        readerRunning = true;

        Log.i(TAG, "Claimed USB HID keyboard " + dev.getDeviceName()
                + " iface=" + intf.getId()
                + " ep=0x" + Integer.toHexString(ep.getAddress())
                + " maxPkt=" + ep.getMaxPacketSize()
                + " restoreReportProto=" + protoRc);

        final int pktSize = Math.max(8, Math.min(64, ep.getMaxPacketSize()));
        readerThread = new Thread(() -> runReadLoop(conn, intf, ep, pktSize), "ArmoryUsbHidKbd");
        readerThread.setDaemon(true);
        readerThread.start();
    }

    private static void sendLedReport(UsbDeviceConnection conn, int ifaceId, boolean numLock, boolean capsLock) {
        if (conn == null) return;
        byte[] leds = new byte[] { (byte) ((numLock ? 0x01 : 0) | (capsLock ? 0x02 : 0)) };
        try {
            conn.controlTransfer(0x21, 0x09, 0x0200, ifaceId, leds, 1, 200);
        } catch (Exception ignored) {
        }
    }

    private void runReadLoop(UsbDeviceConnection conn, UsbInterface intf, UsbEndpoint ep, int pktSize) {
        UsbRequest req = new UsbRequest();
        if (!req.initialize(conn, ep)) {
            Log.w(TAG, "UsbRequest.initialize failed");
            closeConnection();
            return;
        }
        activeRequest = req;
        ByteBuffer buf = ByteBuffer.allocate(pktSize);
        boolean loggedFirst = false;

        try {
            while (readerRunning) {
                Arrays.fill(buf.array(), (byte) 0);
                buf.clear();
                if (!req.queue(buf, pktSize)) {
                    Log.w(TAG, "UsbRequest.queue returned false");
                    break;
                }
                UsbRequest done = conn.requestWait();
                if (!readerRunning || done == null) {
                    break;
                }
                int len = buf.position();
                if (!loggedFirst) {
                    loggedFirst = true;
                    Log.i(TAG, "First USB HID keyboard report len=" + len);
                }
                if (len < 8) {
                    continue;
                }
                byte[] raw = buf.array();
                int offset = 0;
                // Handle rare 9-byte Report-ID=1 prefixed report if a receiver ignores SET_PROTOCOL.
                if (len == 9 && raw[0] == 1) {
                    offset = 1;
                }
                final int mods = raw[offset] & 0xFF;
                final int[] keys = new int[6];
                for (int i = 0; i < 6; i++) {
                    keys[i] = raw[offset + 2 + i] & 0xFF;
                }
                // USB HID ErrorRollOver (0x01): ignore corrupted overflow packet.
                if (keys[0] == 0x01) {
                    continue;
                }
                mainHandler.post(() -> processHidReport(conn, intf.getId(), mods, keys));
            }
        } catch (Exception e) {
            if (readerRunning) {
                Log.w(TAG, "USB HID read loop ended: " + e.getMessage());
            }
        } finally {
            try {
                req.close();
            } catch (Exception ignored) {
            }
            if (readerRunning) {
                mainHandler.post(this::closeConnection);
            }
        }
    }

    private void processHidReport(UsbDeviceConnection conn, int ifaceId, int mods, int[] keys) {
        if (!activityActive) {
            prevModifiers = mods;
            System.arraycopy(keys, 0, prevUsages, 0, 6);
            cancelRepeat();
            return;
        }
        long now = SystemClock.uptimeMillis();
        int meta = buildMetaState(mods, capsLockOn);

        // Emit modifier press/release transitions so Shift/Ctrl/Alt shortcuts work normally.
        int modDiff = prevModifiers ^ mods;
        if (modDiff != 0) {
            emitModifierTransitions(modDiff, mods, meta, now);
        }

        // Key releases first
        for (int oldU : prevUsages) {
            if (oldU == 0) continue;
            if (!containsUsage(keys, oldU)) {
                if (oldU == repeatUsage) {
                    cancelRepeat();
                }
                int kc = hidUsageToKeyCode(oldU);
                if (kc != KeyEvent.KEYCODE_UNKNOWN) {
                    int keyMeta = isNumpadUsage(oldU) ? (meta & ~KeyEvent.META_SHIFT_MASK) : meta;
                    dispatchToListener(new KeyEvent(
                            now, now, KeyEvent.ACTION_UP, kc, 0, keyMeta,
                            KeyCharacterMap.VIRTUAL_KEYBOARD, 0, 0, InputDevice.SOURCE_KEYBOARD));
                }
            }
        }

        // Key presses next
        for (int newU : keys) {
            if (newU == 0) continue;
            if (!containsUsage(prevUsages, newU)) {
                if (newU == 0x39) {
                    capsLockOn = !capsLockOn;
                    continue;
                }
                if (newU == 0x53) {
                    // Keep numpad permanently in digit mode so accidental Num Lock presses never disable digits.
                    continue;
                }
                int kc = hidUsageToKeyCode(newU);
                if (kc != KeyEvent.KEYCODE_UNKNOWN) {
                    int keyMeta = isNumpadUsage(newU) ? (meta & ~KeyEvent.META_SHIFT_MASK) : meta;
                    dispatchToListener(new KeyEvent(
                            now, now, KeyEvent.ACTION_DOWN, kc, 0, keyMeta,
                            KeyCharacterMap.VIRTUAL_KEYBOARD, 0, 0, InputDevice.SOURCE_KEYBOARD));
                    startRepeat(newU, kc, keyMeta, now);
                }
            }
        }

        prevModifiers = mods;
        System.arraycopy(keys, 0, prevUsages, 0, 6);
    }

    private void startRepeat(int usage, int keyCode, int meta, long downTime) {
        cancelRepeat();
        repeatUsage = usage;
        repeatKeyCode = keyCode;
        repeatMeta = meta;
        repeatDownTime = downTime;
        repeatCount = 0;
        mainHandler.postDelayed(repeatTask, REPEAT_DELAY_MS);
    }

    private void cancelRepeat() {
        mainHandler.removeCallbacks(repeatTask);
        repeatUsage = 0;
        repeatKeyCode = KeyEvent.KEYCODE_UNKNOWN;
        repeatCount = 0;
    }

    private void emitModifierTransitions(int modDiff, int newMods, int meta, long now) {
        final int[] bits = { 0x01, 0x02, 0x04, 0x08, 0x10, 0x20, 0x40, 0x80 };
        final int[] kcs = {
                KeyEvent.KEYCODE_CTRL_LEFT,
                KeyEvent.KEYCODE_SHIFT_LEFT,
                KeyEvent.KEYCODE_ALT_LEFT,
                KeyEvent.KEYCODE_META_LEFT,
                KeyEvent.KEYCODE_CTRL_RIGHT,
                KeyEvent.KEYCODE_SHIFT_RIGHT,
                KeyEvent.KEYCODE_ALT_RIGHT,
                KeyEvent.KEYCODE_META_RIGHT
        };
        for (int i = 0; i < bits.length; i++) {
            if ((modDiff & bits[i]) != 0) {
                int action = ((newMods & bits[i]) != 0) ? KeyEvent.ACTION_DOWN : KeyEvent.ACTION_UP;
                dispatchToListener(new KeyEvent(
                        now, now, action, kcs[i], 0, meta,
                        KeyCharacterMap.VIRTUAL_KEYBOARD, 0, 0, InputDevice.SOURCE_KEYBOARD));
            }
        }
    }

    private void dispatchToListener(KeyEvent ev) {
        if (listener != null && activityActive) {
            listener.onUsbKeyEvent(ev);
        }
    }

    private synchronized void closeConnection() {
        readerRunning = false;
        cancelRepeat();
        UsbRequest req = activeRequest;
        activeRequest = null;
        if (req != null) {
            try {
                req.cancel();
            } catch (Exception ignored) {
            }
        }
        UsbDeviceConnection conn = activeConnection;
        UsbInterface intf = activeInterface;
        activeConnection = null;
        activeInterface = null;
        activeDevice = null;
        if (conn != null) {
            if (intf != null) {
                try {
                    conn.releaseInterface(intf);
                } catch (Exception ignored) {
                }
            }
            try {
                conn.close();
            } catch (Exception ignored) {
            }
        }
        readerThread = null;
    }

    private static boolean containsUsage(int[] arr, int target) {
        for (int v : arr) {
            if (v == target) return true;
        }
        return false;
    }

    private static int buildMetaState(int mods, boolean capsLock) {
        int m = 0;
        if ((mods & 0x01) != 0) m |= KeyEvent.META_CTRL_ON | KeyEvent.META_CTRL_LEFT_ON;
        if ((mods & 0x10) != 0) m |= KeyEvent.META_CTRL_ON | KeyEvent.META_CTRL_RIGHT_ON;
        if ((mods & 0x02) != 0) m |= KeyEvent.META_SHIFT_ON | KeyEvent.META_SHIFT_LEFT_ON;
        if ((mods & 0x20) != 0) m |= KeyEvent.META_SHIFT_ON | KeyEvent.META_SHIFT_RIGHT_ON;
        if ((mods & 0x04) != 0) m |= KeyEvent.META_ALT_ON | KeyEvent.META_ALT_LEFT_ON;
        if ((mods & 0x40) != 0) m |= KeyEvent.META_ALT_ON | KeyEvent.META_ALT_RIGHT_ON;
        if ((mods & 0x08) != 0) m |= KeyEvent.META_META_ON | KeyEvent.META_META_LEFT_ON;
        if ((mods & 0x80) != 0) m |= KeyEvent.META_META_ON | KeyEvent.META_META_RIGHT_ON;
        if (capsLock) m |= KeyEvent.META_CAPS_LOCK_ON;
        return m;
    }

    static boolean isNumpadUsage(int usage) {
        return (usage >= 0x54 && usage <= 0x63) || usage == 0x67 || usage == 0x85;
    }

    static int hidUsageToKeyCode(int usage) {
        if (usage >= 0x04 && usage <= 0x1D) {
            return KeyEvent.KEYCODE_A + (usage - 0x04);
        }
        if (usage >= 0x1E && usage <= 0x26) {
            return KeyEvent.KEYCODE_1 + (usage - 0x1E);
        }
        if (usage >= 0x3A && usage <= 0x45) {
            return KeyEvent.KEYCODE_F1 + (usage - 0x3A);
        }
        if (usage >= 0x59 && usage <= 0x61) {
            // Numpad 1..9 -> standard digits 1..9 (bypasses Fire OS Live TV channel handler)
            return KeyEvent.KEYCODE_1 + (usage - 0x59);
        }
        switch (usage) {
            case 0x27: return KeyEvent.KEYCODE_0;
            case 0x28: return KeyEvent.KEYCODE_ENTER;
            case 0x29: return KeyEvent.KEYCODE_ESCAPE;
            case 0x2A: return KeyEvent.KEYCODE_DEL;
            case 0x2B: return KeyEvent.KEYCODE_TAB;
            case 0x2C: return KeyEvent.KEYCODE_SPACE;
            case 0x2D: return KeyEvent.KEYCODE_MINUS;
            case 0x2E: return KeyEvent.KEYCODE_EQUALS;
            case 0x2F: return KeyEvent.KEYCODE_LEFT_BRACKET;
            case 0x30: return KeyEvent.KEYCODE_RIGHT_BRACKET;
            case 0x31: return KeyEvent.KEYCODE_BACKSLASH;
            case 0x32: return KeyEvent.KEYCODE_BACKSLASH;
            case 0x33: return KeyEvent.KEYCODE_SEMICOLON;
            case 0x34: return KeyEvent.KEYCODE_APOSTROPHE;
            case 0x35: return KeyEvent.KEYCODE_GRAVE;
            case 0x36: return KeyEvent.KEYCODE_COMMA;
            case 0x37: return KeyEvent.KEYCODE_PERIOD;
            case 0x38: return KeyEvent.KEYCODE_SLASH;
            case 0x49: return KeyEvent.KEYCODE_INSERT;
            case 0x4A: return KeyEvent.KEYCODE_MOVE_HOME;
            case 0x4B: return KeyEvent.KEYCODE_PAGE_UP;
            case 0x4C: return KeyEvent.KEYCODE_FORWARD_DEL;
            case 0x4D: return KeyEvent.KEYCODE_MOVE_END;
            case 0x4E: return KeyEvent.KEYCODE_PAGE_DOWN;
            case 0x4F: return KeyEvent.KEYCODE_DPAD_RIGHT;
            case 0x50: return KeyEvent.KEYCODE_DPAD_LEFT;
            case 0x51: return KeyEvent.KEYCODE_DPAD_DOWN;
            case 0x52: return KeyEvent.KEYCODE_DPAD_UP;
            // Numpad operators, 0, dot, enter
            case 0x54: return KeyEvent.KEYCODE_SLASH;
            case 0x55: return KeyEvent.KEYCODE_STAR;
            case 0x56: return KeyEvent.KEYCODE_MINUS;
            case 0x57: return KeyEvent.KEYCODE_PLUS;
            case 0x58: return KeyEvent.KEYCODE_ENTER;
            case 0x62: return KeyEvent.KEYCODE_0;
            case 0x63: return KeyEvent.KEYCODE_PERIOD;
            case 0x65: return KeyEvent.KEYCODE_MENU;
            case 0x67: return KeyEvent.KEYCODE_EQUALS;
            case 0x85: return KeyEvent.KEYCODE_COMMA;
            default:   return KeyEvent.KEYCODE_UNKNOWN;
        }
    }
}
