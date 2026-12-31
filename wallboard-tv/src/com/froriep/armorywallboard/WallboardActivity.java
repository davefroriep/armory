package com.froriep.armorywallboard;

import android.app.Activity;
import android.content.Context;
import android.content.Intent;
import android.graphics.Bitmap;
import android.graphics.Color;
import android.hardware.usb.UsbDevice;
import android.hardware.usb.UsbManager;
import android.net.ConnectivityManager;
import android.net.Network;
import android.net.Uri;
import android.os.Build;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.util.Log;
import android.view.InputDevice;
import android.view.KeyCharacterMap;
import android.view.KeyEvent;
import android.view.MotionEvent;
import android.view.PointerIcon;
import android.view.View;
import android.view.ViewGroup;
import android.view.WindowManager;
import android.view.inputmethod.InputMethodManager;
import android.webkit.RenderProcessGoneDetail;
import android.webkit.WebResourceError;
import android.webkit.WebResourceRequest;
import android.webkit.WebResourceResponse;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.widget.FrameLayout;

/**
 * Fullscreen Fire TV kiosk WebView activity for the Armory Fit gym wallboard.
 * Handles auto-retry on network disconnects / boot-before-Wi-Fi races, pauses cleanly
 * while asleep without dropping pending retries, reloads automatically on resume or
 * network recovery if not loaded, and skips redundant reloads on identical live URLs.
 */
public class WallboardActivity extends Activity {
    private static final String TAG = "ArmoryWallboard";
    private static final String DEFAULT_URL = "http://192.168.1.152:8766/wallboard";
    private static final String RECONNECTING_BASE_URL = "about:reconnecting";
    private static final long RETRY_DELAY_MS = 3000L;
    private static final long LOAD_WATCHDOG_MS = 10000L;

    private final Handler handler = new Handler(Looper.getMainLooper());
    private WebView webView;
    private float mouseHotspotDx = 0f;
    private float mouseHotspotDy = 0f;
    private UsbHidKeyboardReader usbKeyboard;
    private ConnectivityManager connectivityManager;
    private ConnectivityManager.NetworkCallback networkCallback;

    private String currentUrl = DEFAULT_URL;
    private boolean activityResumed = false;
    private boolean retryScheduled = false;
    private boolean pageLoadedOk = false;
    private boolean loadInFlight = false;
    private boolean currentLoadHadError = false;
    private boolean showingReconnecting = false;
    private int loadGeneration = 0;

    private final Runnable retryTask = new Runnable() {
        @Override
        public void run() {
            retryScheduled = false;
            if (webView == null || isFinishing() || !activityResumed) {
                return;
            }
            startLoadCurrentUrl("retry");
        }
    };

    private final Runnable loadWatchdogTask = new Runnable() {
        @Override
        public void run() {
            if (webView == null || isFinishing() || !activityResumed || pageLoadedOk) {
                return;
            }
            Log.w(TAG, "Load watchdog timeout (" + LOAD_WATCHDOG_MS + "ms) for " + currentUrl + "; retrying");
            currentLoadHadError = true;
            showReconnectingAndRetry();
        }
    };

    private static boolean isHttpUrl(String url) {
        return url != null && (url.startsWith("http://") || url.startsWith("https://"));
    }

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);

        getWindow().addFlags(
                WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON
                        | WindowManager.LayoutParams.FLAG_TURN_SCREEN_ON
                        | WindowManager.LayoutParams.FLAG_SHOW_WHEN_LOCKED
                        | WindowManager.LayoutParams.FLAG_DISMISS_KEYGUARD
                        | WindowManager.LayoutParams.FLAG_ALT_FOCUSABLE_IM);
        getWindow().setSoftInputMode(WindowManager.LayoutParams.SOFT_INPUT_STATE_ALWAYS_HIDDEN);

        applyImmersiveMode();

        FrameLayout root = new FrameLayout(this);
        root.setBackgroundColor(Color.parseColor("#070b12"));

        initFireTvMouseHotspotOffset();

        webView = new WebView(this) {
            @Override
            public PointerIcon onResolvePointerIcon(MotionEvent event, int pointerIndex) {
                if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.N && (mouseHotspotDx != 0f || mouseHotspotDy != 0f)) {
                    // Keep Fire OS locked to the single circle cursor so button hover never
                    // jumps to TYPE_HAND's different hotspot.
                    return PointerIcon.getSystemIcon(getContext(), PointerIcon.TYPE_ARROW);
                }
                return super.onResolvePointerIcon(event, pointerIndex);
            }

            @Override
            public boolean dispatchGenericMotionEvent(MotionEvent ev) {
                if (shouldCenterFireTvMouse(ev)) {
                    float sx = clampMouseShift(ev.getX(), mouseHotspotDx, getWidth());
                    float sy = clampMouseShift(ev.getY(), mouseHotspotDy, getHeight());
                    ev.offsetLocation(sx, sy);
                    try {
                        return super.dispatchGenericMotionEvent(ev);
                    } finally {
                        ev.offsetLocation(-sx, -sy);
                    }
                }
                return super.dispatchGenericMotionEvent(ev);
            }

            @Override
            public boolean dispatchTouchEvent(MotionEvent ev) {
                if (shouldCenterFireTvMouse(ev)) {
                    float sx = clampMouseShift(ev.getX(), mouseHotspotDx, getWidth());
                    float sy = clampMouseShift(ev.getY(), mouseHotspotDy, getHeight());
                    ev.offsetLocation(sx, sy);
                    try {
                        return super.dispatchTouchEvent(ev);
                    } finally {
                        ev.offsetLocation(-sx, -sy);
                    }
                }
                return super.dispatchTouchEvent(ev);
            }
        };
        configureWebView(webView);
        root.addView(webView, new FrameLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT,
                ViewGroup.LayoutParams.MATCH_PARENT));
        setContentView(root);
        webView.requestFocus();

        currentUrl = extractUrlFromIntent(getIntent(), DEFAULT_URL);
        registerNetworkRecoveryCallback();

        usbKeyboard = new UsbHidKeyboardReader(this, this::handleUsbKeyEvent);
        usbKeyboard.start();
    }

    private void registerNetworkRecoveryCallback() {
        if (Build.VERSION.SDK_INT < Build.VERSION_CODES.N) return;
        try {
            connectivityManager = (ConnectivityManager) getSystemService(Context.CONNECTIVITY_SERVICE);
            if (connectivityManager == null) return;
            networkCallback = new ConnectivityManager.NetworkCallback() {
                @Override
                public void onAvailable(Network network) {
                    handler.post(() -> {
                        if (webView == null || isFinishing()) return;
                        if (!isLivePageLoaded() && !loadInFlight && activityResumed) {
                            Log.i(TAG, "Network available while not loaded; reloading " + currentUrl);
                            startLoadCurrentUrl("networkAvailable");
                        }
                    });
                }
            };
            connectivityManager.registerDefaultNetworkCallback(networkCallback);
        } catch (Exception ex) {
            Log.w(TAG, "Unable to register NetworkCallback: " + ex.getMessage());
            networkCallback = null;
        }
    }

    private void unregisterNetworkRecoveryCallback() {
        if (connectivityManager != null && networkCallback != null) {
            try {
                connectivityManager.unregisterNetworkCallback(networkCallback);
            } catch (Exception ignored) {
            }
        }
        networkCallback = null;
    }

    private boolean isLivePageLoaded() {
        if (!pageLoadedOk || currentLoadHadError || showingReconnecting || webView == null) {
            return false;
        }
        return isHttpUrl(webView.getUrl());
    }

    private void startLoadCurrentUrl(String reason) {
        if (webView == null || isFinishing()) return;
        cancelRetry();
        cancelLoadWatchdog();
        loadGeneration++;
        pageLoadedOk = false;
        loadInFlight = true;
        currentLoadHadError = false;
        showingReconnecting = false;
        Log.i(TAG, "Loading wallboard (" + reason + ", gen=" + loadGeneration + "): " + currentUrl);
        webView.stopLoading();
        webView.loadUrl(currentUrl);
        scheduleLoadWatchdog();
    }

    private void initFireTvMouseHotspotOffset() {
        // Fire OS 6 (AFT* TVs) replaces AOSP's arrow bitmap with a 68x68 px circle whose
        // bright ring center is (32.5, 32.5) px @ 320 dpi (2.0x), while leaving AOSP's
        // pointer_arrow_icon.xml hotSpot at (5dp, 5dp) = (10, 10) px (top-left of circle).
        // Shifting mouse MotionEvents by +11.25 dp (+22.5 px @ 2.0x) centers hover, click,
        // drag, and scroll cleanly on the exact center of the Fire TV circle cursor.
        String model = Build.MODEL != null ? Build.MODEL : "";
        String mfg = Build.MANUFACTURER != null ? Build.MANUFACTURER : "";
        boolean isFireTv = model.startsWith("AFT") || "Amazon".equalsIgnoreCase(mfg);
        if (isFireTv) {
            float density = getResources().getDisplayMetrics().density;
            mouseHotspotDx = 11.25f * density;
            mouseHotspotDy = 11.25f * density;
            Log.i(TAG, "Fire TV circle-cursor center offset enabled: dx=" + mouseHotspotDx
                    + "px dy=" + mouseHotspotDy + "px (density=" + density + " model=" + model + ")");
        }
    }

    private boolean shouldCenterFireTvMouse(MotionEvent ev) {
        if (ev == null || (mouseHotspotDx == 0f && mouseHotspotDy == 0f)) return false;
        if (ev.getPointerCount() <= 0) return false;
        int tool = ev.getToolType(0);
        if (tool == MotionEvent.TOOL_TYPE_MOUSE) return true;
        int src = ev.getSource();
        return (src & InputDevice.SOURCE_MOUSE) == InputDevice.SOURCE_MOUSE;
    }

    private static float clampMouseShift(float pos, float delta, int bound) {
        if (bound <= 1) return delta;
        float maxShift = Math.max(0f, (bound - 1f) - pos);
        return Math.min(delta, maxShift);
    }

    private void configureWebView(WebView wv) {
        wv.setBackgroundColor(Color.parseColor("#070b12"));
        wv.setVerticalScrollBarEnabled(false);
        wv.setHorizontalScrollBarEnabled(false);
        wv.setFocusable(true);
        wv.setFocusableInTouchMode(true);
        wv.setOnTouchListener((v, ev) -> {
            if (!v.hasFocus()) {
                v.requestFocus();
            }
            return false;
        });

        WebSettings s = wv.getSettings();
        s.setJavaScriptEnabled(true);
        s.setDomStorageEnabled(true);
        s.setMediaPlaybackRequiresUserGesture(false);
        // Server sends Cache-Control: no-store on /wallboard & /api/*; LOAD_DEFAULT lets thumbnails cache locally
        s.setCacheMode(WebSettings.LOAD_DEFAULT);
        s.setUseWideViewPort(true);
        s.setLoadWithOverviewMode(true);
        s.setTextZoom(100);
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.LOLLIPOP) {
            s.setMixedContentMode(WebSettings.MIXED_CONTENT_ALWAYS_ALLOW);
        }

        wv.setWebViewClient(new WebViewClient() {
            @Override
            public void onPageStarted(WebView view, String url, Bitmap favicon) {
                super.onPageStarted(view, url, favicon);
                if (isHttpUrl(url)) {
                    currentLoadHadError = false;
                    showingReconnecting = false;
                }
            }

            @Override
            public void onPageFinished(WebView view, String url) {
                super.onPageFinished(view, url);
                // Critical: Android WebView fires onPageFinished(failedHttpUrl) immediately
                // AFTER onReceivedError() for failed navigations. Never mark pageLoadedOk=true
                // or cancel retries if the current load failed or we're showing the fallback HTML.
                if (currentLoadHadError || showingReconnecting) {
                    return;
                }
                String liveUrl = view != null ? view.getUrl() : url;
                if (isHttpUrl(url) && isHttpUrl(liveUrl)) {
                    pageLoadedOk = true;
                    loadInFlight = false;
                    cancelRetry();
                    cancelLoadWatchdog();
                    Log.i(TAG, "Wallboard page loaded cleanly: " + liveUrl);
                }
            }

            @Override
            public void onReceivedError(WebView view, WebResourceRequest request, WebResourceError error) {
                if (request != null && request.isForMainFrame()) {
                    Log.w(TAG, "Main-frame load error for " + request.getUrl() + ": "
                            + (error != null ? error.getErrorCode() + " " + error.getDescription() : "unknown"));
                    currentLoadHadError = true;
                    showReconnectingAndRetry();
                }
            }

            @Override
            @SuppressWarnings("deprecation")
            public void onReceivedError(WebView view, int errorCode, String description, String failingUrl) {
                if (failingUrl == null || failingUrl.equals(currentUrl)) {
                    Log.w(TAG, "Legacy load error (" + errorCode + " " + description + ") for " + failingUrl);
                    currentLoadHadError = true;
                    showReconnectingAndRetry();
                }
            }

            @Override
            public void onReceivedHttpError(WebView view, WebResourceRequest request, WebResourceResponse errorResponse) {
                if (request != null && request.isForMainFrame()
                        && errorResponse != null && errorResponse.getStatusCode() >= 500) {
                    Log.w(TAG, "Main-frame HTTP " + errorResponse.getStatusCode() + " for " + request.getUrl());
                    currentLoadHadError = true;
                    showReconnectingAndRetry();
                }
            }

            @Override
            public boolean onRenderProcessGone(WebView view, RenderProcessGoneDetail detail) {
                Log.w(TAG, "WebView render process gone; recovering");
                currentLoadHadError = true;
                showReconnectingAndRetry();
                return true;
            }
        });
    }

    private void showReconnectingAndRetry() {
        if (webView == null || isFinishing()) return;
        cancelLoadWatchdog();
        pageLoadedOk = false;
        loadInFlight = false;
        currentLoadHadError = true;
        if (!showingReconnecting) {
            showingReconnecting = true;
            String html = "<!doctype html><html><body style=\"margin:0;height:100vh;display:flex;"
                    + "align-items:center;justify-content:center;background:#070b12;color:#8fa2bf;"
                    + "font-family:sans-serif;font-size:28px;font-weight:700;\">"
                    + "Armory Wallboard &mdash; Reconnecting&hellip;</body></html>";
            webView.loadDataWithBaseURL(RECONNECTING_BASE_URL, html, "text/html", "utf-8", null);
        }
        if (activityResumed) {
            scheduleRetry();
        }
    }

    private void scheduleRetry() {
        if (retryScheduled || !activityResumed) return;
        retryScheduled = true;
        handler.postDelayed(retryTask, RETRY_DELAY_MS);
    }

    private void cancelRetry() {
        retryScheduled = false;
        handler.removeCallbacks(retryTask);
    }

    private void scheduleLoadWatchdog() {
        cancelLoadWatchdog();
        if (activityResumed) {
            handler.postDelayed(loadWatchdogTask, LOAD_WATCHDOG_MS);
        }
    }

    private void cancelLoadWatchdog() {
        handler.removeCallbacks(loadWatchdogTask);
    }

    private static String extractUrlFromIntent(Intent intent, String fallback) {
        if (intent == null) return fallback;
        Uri data = intent.getData();
        if (data == null) return fallback;
        String scheme = data.getScheme();
        if ("http".equalsIgnoreCase(scheme) || "https".equalsIgnoreCase(scheme)) {
            return data.toString();
        }
        return fallback;
    }

    private void applyImmersiveMode() {
        View decor = getWindow().getDecorView();
        decor.setSystemUiVisibility(
                View.SYSTEM_UI_FLAG_FULLSCREEN
                        | View.SYSTEM_UI_FLAG_HIDE_NAVIGATION
                        | View.SYSTEM_UI_FLAG_IMMERSIVE_STICKY
                        | View.SYSTEM_UI_FLAG_LAYOUT_STABLE
                        | View.SYSTEM_UI_FLAG_LAYOUT_FULLSCREEN
                        | View.SYSTEM_UI_FLAG_LAYOUT_HIDE_NAVIGATION);
    }

    @Override
    protected void onNewIntent(Intent intent) {
        super.onNewIntent(intent);
        if (intent != null && UsbManager.ACTION_USB_DEVICE_ATTACHED.equals(intent.getAction())) {
            UsbDevice dev = intent.getParcelableExtra(UsbManager.EXTRA_DEVICE);
            if (usbKeyboard != null) {
                usbKeyboard.onDeviceAttachedIntent(dev);
            }
            if (!isLivePageLoaded() && activityResumed) {
                startLoadCurrentUrl("usbAttachRecover");
            }
            return;
        }
        setIntent(intent);
        String nextUrl = extractUrlFromIntent(intent, currentUrl);
        boolean sameLoadedPage = isLivePageLoaded() && nextUrl.equals(currentUrl);
        currentUrl = nextUrl;
        applyImmersiveMode();
        if (sameLoadedPage) {
            // Avoid black-flash WebView reloads when OptiPlex sends a redundant wake intent
            // for the exact URL already cleanly loaded on screen.
            return;
        }
        pageLoadedOk = false;
        if (activityResumed) {
            startLoadCurrentUrl("onNewIntent");
        }
    }

    private void hideSoftKeyboard() {
        try {
            InputMethodManager imm = (InputMethodManager) getSystemService(Context.INPUT_METHOD_SERVICE);
            if (imm != null && webView != null) {
                imm.hideSoftInputFromWindow(webView.getWindowToken(), 0);
            }
        } catch (Exception ignored) {
        }
    }

    @Override
    protected void onResume() {
        super.onResume();
        activityResumed = true;
        applyImmersiveMode();
        if (webView != null) {
            webView.onResume();
            webView.requestFocus();
            hideSoftKeyboard();
            if (!isLivePageLoaded()) {
                startLoadCurrentUrl("onResumeRecover");
            }
        }
        if (usbKeyboard != null) {
            usbKeyboard.setActivityActive(true);
        }
    }

    @Override
    protected void onPause() {
        activityResumed = false;
        loadInFlight = false;
        cancelRetry();
        cancelLoadWatchdog();
        if (usbKeyboard != null) {
            usbKeyboard.setActivityActive(false);
        }
        if (webView != null) {
            webView.onPause();
        }
        super.onPause();
    }

    @Override
    public void onWindowFocusChanged(boolean hasFocus) {
        super.onWindowFocusChanged(hasFocus);
        if (hasFocus) {
            applyImmersiveMode();
            if (webView != null && !webView.hasFocus()) {
                webView.requestFocus();
            }
        }
    }

    @Override
    public void onBackPressed() {
        if (webView != null) {
            webView.evaluateJavascript("window.__armoryCloseOverlays && window.__armoryCloseOverlays();", null);
        }
    }

    static String mapMediaKeyAction(int keyCode) {
        switch (keyCode) {
            case KeyEvent.KEYCODE_F3:
            case KeyEvent.KEYCODE_SEARCH:
                return "search";
            case KeyEvent.KEYCODE_F4:
            case KeyEvent.KEYCODE_CALCULATOR:
                return "calc";
            case KeyEvent.KEYCODE_F5:
            case KeyEvent.KEYCODE_MUSIC:
            case KeyEvent.KEYCODE_MEDIA_AUDIO_TRACK:
                return "music";
            case KeyEvent.KEYCODE_F6:
            case KeyEvent.KEYCODE_MEDIA_PREVIOUS:
            case KeyEvent.KEYCODE_MEDIA_REWIND:
                return "prev";
            case KeyEvent.KEYCODE_F7:
            case KeyEvent.KEYCODE_MEDIA_PLAY_PAUSE:
            case KeyEvent.KEYCODE_MEDIA_PLAY:
            case KeyEvent.KEYCODE_MEDIA_PAUSE:
                return "toggle";
            case KeyEvent.KEYCODE_F8:
            case KeyEvent.KEYCODE_MEDIA_NEXT:
            case KeyEvent.KEYCODE_MEDIA_FAST_FORWARD:
                return "next";
            case KeyEvent.KEYCODE_F9:
            case KeyEvent.KEYCODE_VOLUME_MUTE:
            case KeyEvent.KEYCODE_MUTE:
                return "duck";
            case KeyEvent.KEYCODE_F10:
            case KeyEvent.KEYCODE_VOLUME_DOWN:
                return "vol_down";
            case KeyEvent.KEYCODE_F11:
            case KeyEvent.KEYCODE_VOLUME_UP:
                return "vol_up";
            default:
                return null;
        }
    }

    static int remapNumpadKeyCode(int keyCode) {
        if (keyCode >= KeyEvent.KEYCODE_NUMPAD_0 && keyCode <= KeyEvent.KEYCODE_NUMPAD_9) {
            return KeyEvent.KEYCODE_0 + (keyCode - KeyEvent.KEYCODE_NUMPAD_0);
        }
        switch (keyCode) {
            case KeyEvent.KEYCODE_NUMPAD_DOT:
                return KeyEvent.KEYCODE_PERIOD;
            case KeyEvent.KEYCODE_NUMPAD_ENTER:
                return KeyEvent.KEYCODE_ENTER;
            case KeyEvent.KEYCODE_NUMPAD_ADD:
                return KeyEvent.KEYCODE_PLUS;
            case KeyEvent.KEYCODE_NUMPAD_SUBTRACT:
                return KeyEvent.KEYCODE_MINUS;
            case KeyEvent.KEYCODE_NUMPAD_MULTIPLY:
                return KeyEvent.KEYCODE_STAR;
            case KeyEvent.KEYCODE_NUMPAD_DIVIDE:
                return KeyEvent.KEYCODE_SLASH;
            case KeyEvent.KEYCODE_NUMPAD_EQUALS:
                return KeyEvent.KEYCODE_EQUALS;
            case KeyEvent.KEYCODE_NUMPAD_COMMA:
                return KeyEvent.KEYCODE_COMMA;
            default:
                return KeyEvent.KEYCODE_UNKNOWN;
        }
    }

    private boolean handleWallboardSpecialKey(KeyEvent event) {
        if (event == null || webView == null) return false;
        int kc = event.getKeyCode();
        String mediaAct = mapMediaKeyAction(kc);
        if (mediaAct != null) {
            if (event.getAction() == KeyEvent.ACTION_DOWN) {
                boolean allowRepeat = "vol_up".equals(mediaAct) || "vol_down".equals(mediaAct);
                if (event.getRepeatCount() == 0 || allowRepeat) {
                    hideSoftKeyboard();
                    webView.evaluateJavascript("window.__armoryMediaKey && window.__armoryMediaKey('" + mediaAct + "');", null);
                }
            }
            return true;
        }
        if (kc == KeyEvent.KEYCODE_ESCAPE || kc == KeyEvent.KEYCODE_BACK) {
            if (event.getAction() == KeyEvent.ACTION_DOWN && event.getRepeatCount() == 0) {
                hideSoftKeyboard();
                webView.evaluateJavascript("window.__armoryCloseOverlays && window.__armoryCloseOverlays();", null);
            }
            return true;
        }
        if (kc == KeyEvent.KEYCODE_MENU) {
            if (event.getAction() == KeyEvent.ACTION_DOWN && event.getRepeatCount() == 0) {
                webView.clearCache(false);
                startLoadCurrentUrl("menuKeyReload");
            }
            return true;
        }
        return false;
    }

    private void handleUsbKeyEvent(KeyEvent event) {
        if (event == null || webView == null) return;
        if (handleWallboardSpecialKey(event)) return;
        if (!webView.hasFocus()) {
            webView.requestFocus();
        }
        webView.dispatchKeyEvent(event);
    }

    @Override
    public boolean dispatchKeyEvent(KeyEvent event) {
        if (event != null && webView != null) {
            if (handleWallboardSpecialKey(event)) {
                return true;
            }
            int kc = event.getKeyCode();
            int remapped = remapNumpadKeyCode(kc);
            if (remapped != KeyEvent.KEYCODE_UNKNOWN) {
                if (event.getAction() == KeyEvent.ACTION_DOWN || event.getAction() == KeyEvent.ACTION_UP) {
                    KeyEvent mapped = new KeyEvent(
                            event.getDownTime(),
                            event.getEventTime(),
                            event.getAction(),
                            remapped,
                            event.getRepeatCount(),
                            event.getMetaState() & ~KeyEvent.META_NUM_LOCK_ON,
                            KeyCharacterMap.VIRTUAL_KEYBOARD,
                            0,
                            event.getFlags(),
                            event.getSource());
                    webView.dispatchKeyEvent(mapped);
                }
                return true;
            }
        }
        return super.dispatchKeyEvent(event);
    }

    @Override
    public boolean onKeyDown(int keyCode, KeyEvent event) {
        if (keyCode == KeyEvent.KEYCODE_MENU && webView != null) {
            webView.clearCache(false);
            startLoadCurrentUrl("menuKeyDown");
            return true;
        }
        if ((keyCode == KeyEvent.KEYCODE_ESCAPE || keyCode == KeyEvent.KEYCODE_BACK) && webView != null) {
            hideSoftKeyboard();
            webView.evaluateJavascript("window.__armoryCloseOverlays && window.__armoryCloseOverlays();", null);
            return true;
        }
        return super.onKeyDown(keyCode, event);
    }

    @Override
    public boolean onKeyUp(int keyCode, KeyEvent event) {
        if (keyCode == KeyEvent.KEYCODE_ESCAPE || keyCode == KeyEvent.KEYCODE_BACK) {
            return true;
        }
        return super.onKeyUp(keyCode, event);
    }

    @Override
    protected void onDestroy() {
        activityResumed = false;
        unregisterNetworkRecoveryCallback();
        if (usbKeyboard != null) {
            usbKeyboard.stop();
            usbKeyboard = null;
        }
        cancelRetry();
        cancelLoadWatchdog();
        if (webView != null) {
            webView.stopLoading();
            webView.destroy();
            webView = null;
        }
        super.onDestroy();
    }
}
