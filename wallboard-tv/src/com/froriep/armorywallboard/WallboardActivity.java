package com.froriep.armorywallboard;

import android.app.Activity;
import android.content.Context;
import android.content.Intent;
import android.graphics.Color;
import android.net.Uri;
import android.os.Build;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.view.KeyCharacterMap;
import android.view.KeyEvent;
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
 * Handles auto-retry on network disconnects, keeps the display awake while visible,
 * and reloads cleanly on incoming VIEW intents without leaking tabs.
 */
public class WallboardActivity extends Activity {
    private static final String DEFAULT_URL = "http://192.168.1.152:8766/wallboard";
    private static final long RETRY_DELAY_MS = 3000L;

    private final Handler handler = new Handler(Looper.getMainLooper());
    private WebView webView;
    private String currentUrl = DEFAULT_URL;
    private boolean retryScheduled = false;

    private final Runnable retryTask = new Runnable() {
        @Override
        public void run() {
            retryScheduled = false;
            if (webView != null && !isFinishing()) {
                webView.loadUrl(currentUrl);
            }
        }
    };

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

        webView = new WebView(this);
        configureWebView(webView);
        root.addView(webView, new FrameLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT,
                ViewGroup.LayoutParams.MATCH_PARENT));
        setContentView(root);
        webView.requestFocus();

        currentUrl = extractUrlFromIntent(getIntent(), DEFAULT_URL);
        webView.loadUrl(currentUrl);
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
            public void onPageFinished(WebView view, String url) {
                super.onPageFinished(view, url);
                if (url != null && (url.startsWith("http://") || url.startsWith("https://"))) {
                    cancelRetry();
                }
            }

            @Override
            public void onReceivedError(WebView view, WebResourceRequest request, WebResourceError error) {
                if (request != null && request.isForMainFrame()) {
                    showReconnectingAndRetry();
                }
            }

            @Override
            @SuppressWarnings("deprecation")
            public void onReceivedError(WebView view, int errorCode, String description, String failingUrl) {
                if (failingUrl == null || failingUrl.equals(currentUrl)) {
                    showReconnectingAndRetry();
                }
            }

            @Override
            public void onReceivedHttpError(WebView view, WebResourceRequest request, WebResourceResponse errorResponse) {
                if (request != null && request.isForMainFrame()
                        && errorResponse != null && errorResponse.getStatusCode() >= 500) {
                    showReconnectingAndRetry();
                }
            }

            @Override
            public boolean onRenderProcessGone(WebView view, RenderProcessGoneDetail detail) {
                showReconnectingAndRetry();
                return true;
            }
        });
    }

    private void showReconnectingAndRetry() {
        if (webView == null || isFinishing()) return;
        String html = "<!doctype html><html><body style=\"margin:0;height:100vh;display:flex;"
                + "align-items:center;justify-content:center;background:#070b12;color:#8fa2bf;"
                + "font-family:sans-serif;font-size:28px;font-weight:700;\">"
                + "Armory Wallboard &mdash; Reconnecting&hellip;</body></html>";
        webView.loadDataWithBaseURL(null, html, "text/html", "utf-8", null);
        scheduleRetry();
    }

    private void scheduleRetry() {
        if (retryScheduled) return;
        retryScheduled = true;
        handler.postDelayed(retryTask, RETRY_DELAY_MS);
    }

    private void cancelRetry() {
        retryScheduled = false;
        handler.removeCallbacks(retryTask);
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
        setIntent(intent);
        currentUrl = extractUrlFromIntent(intent, currentUrl);
        applyImmersiveMode();
        cancelRetry();
        if (webView != null) {
            webView.loadUrl(currentUrl);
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
        applyImmersiveMode();
        if (webView != null) {
            webView.onResume();
            webView.requestFocus();
            hideSoftKeyboard();
        }
    }

    @Override
    protected void onPause() {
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

    @Override
    public boolean dispatchKeyEvent(KeyEvent event) {
        if (event != null && webView != null) {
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
            cancelRetry();
            webView.clearCache(false);
            webView.loadUrl(currentUrl);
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
        cancelRetry();
        if (webView != null) {
            webView.stopLoading();
            webView.destroy();
            webView = null;
        }
        super.onDestroy();
    }
}
