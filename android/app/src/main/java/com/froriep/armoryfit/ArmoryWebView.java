package com.froriep.armoryfit;

import android.content.Context;
import android.os.Handler;
import android.os.Looper;
import android.util.AttributeSet;
import android.view.View;
import android.webkit.WebView;

import com.getcapacitor.CapacitorWebView;

/**
 * Keeps Chromium JS timers and Capacitor event delivery awake while a workout or
 * Room Voice/Wallboard relay is active and Armory Fit is minimized or the screen is off.
 */
public class ArmoryWebView extends CapacitorWebView {
    private static final Handler MAIN = new Handler(Looper.getMainLooper());

    public ArmoryWebView(Context context, AttributeSet attrs) {
        super(context, attrs);
    }

    static boolean shouldStayAwakeInBackground() {
        return WorkoutForegroundService.running || RoomRelayBridge.isStreamActive();
    }

    @Override
    protected void onWindowVisibilityChanged(int visibility) {
        if (visibility != View.VISIBLE && shouldStayAwakeInBackground()) {
            super.onWindowVisibilityChanged(View.VISIBLE);
            return;
        }
        super.onWindowVisibilityChanged(visibility);
    }

    @Override
    protected void onVisibilityChanged(View changedView, int visibility) {
        if (changedView == this && visibility != View.VISIBLE && shouldStayAwakeInBackground()) {
            super.onVisibilityChanged(changedView, View.VISIBLE);
            return;
        }
        super.onVisibilityChanged(changedView, visibility);
    }

    static void wakeIfNeeded(WebView wv) {
        if (wv == null || !shouldStayAwakeInBackground()) return;
        MAIN.post(() -> {
            if (!shouldStayAwakeInBackground()) return;
            try {
                wv.onResume();
                wv.resumeTimers();
            } catch (Exception ignored) {
            }
        });
    }

    static void allowBackgroundSleepIfIdle(WebView wv) {
        if (wv == null) return;
        MAIN.post(() -> {
            if (WorkoutForegroundService.appVisible || shouldStayAwakeInBackground()) return;
            if (wv instanceof ArmoryWebView) {
                ((ArmoryWebView) wv).allowBackgroundSleepNow();
            }
        });
    }

    private void allowBackgroundSleepNow() {
        try {
            super.onWindowVisibilityChanged(View.GONE);
            super.onVisibilityChanged(this, View.GONE);
        } catch (Exception ignored) {
        }
    }
}
