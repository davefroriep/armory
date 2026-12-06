package com.froriep.armoryfit;

import android.content.Context;
import android.content.Intent;
import android.graphics.Color;
import android.graphics.PixelFormat;
import android.graphics.Typeface;
import android.graphics.drawable.GradientDrawable;
import android.os.Build;
import android.text.TextUtils;
import android.util.TypedValue;
import android.view.Gravity;
import android.view.View;
import android.view.WindowManager;
import android.widget.LinearLayout;
import android.widget.TextView;

/**
 * Floating always-on-top pill shown while Armory Fit is minimized during a timed cardio session.
 * Shows current phase, live countdown, target watts/speed/RPM, and a 5s transition pre-warning.
 */
final class CardioOverlay {
    private final Context ctx;
    private final WindowManager wm;
    private View root;
    private GradientDrawable bg;
    private TextView badge;
    private TextView timeView;
    private TextView detailView;

    CardioOverlay(Context ctx) {
        this.ctx = ctx.getApplicationContext();
        this.wm = (WindowManager) this.ctx.getSystemService(Context.WINDOW_SERVICE);
    }

    void showOrUpdate(
            String phaseLabel,
            int phaseColor,
            long remainingMs,
            String targetText,
            String nextLabel,
            String nextTarget,
            boolean preWarn,
            boolean justChanged,
            boolean openGate,
            boolean complete
    ) {
        if (wm == null || !RestOverlay.canDraw(ctx)) return;
        if (root == null) attach();
        if (root == null) return;

        int strokePx = dp(preWarn || justChanged ? 2 : 1);
        int borderColor;
        String badgeText;
        int badgeColor;
        String timeText;
        int timeColor;
        String detailText;

        if (complete) {
            borderColor = 0xFF22C55E;
            badgeText = "DONE";
            badgeColor = 0xFF22C55E;
            timeText = "✓";
            timeColor = 0xFF86EFAC;
            detailText = "Workout complete · Tap";
        } else if (preWarn) {
            boolean hot = remainingMs <= 2500L;
            borderColor = hot ? 0xFFEF4444 : 0xFFF59E0B;
            badgeText = "NEXT";
            badgeColor = borderColor;
            timeText = formatMmSs(remainingMs);
            timeColor = hot ? 0xFFFCA5A5 : 0xFFFDE68A;
            if (nextLabel != null && !nextLabel.isEmpty()) {
                detailText = "→ " + nextLabel + (nextTarget != null && !nextTarget.isEmpty() ? " · " + nextTarget : "");
            } else {
                detailText = "→ FINISH";
            }
        } else if (openGate) {
            borderColor = 0xFF22D3EE;
            badgeText = "RECOVER";
            badgeColor = 0xFF22D3EE;
            timeText = "HR";
            timeColor = Color.WHITE;
            detailText = "HR recovery · Tap";
        } else if (justChanged) {
            borderColor = phaseColor != 0 ? phaseColor : 0xFF1E9BFF;
            badgeText = "NOW";
            badgeColor = borderColor;
            timeText = formatMmSs(remainingMs);
            timeColor = Color.WHITE;
            String p = phaseLabel != null ? phaseLabel : "";
            detailText = p + (targetText != null && !targetText.isEmpty() ? " · " + targetText : "");
        } else {
            borderColor = phaseColor != 0 ? phaseColor : 0xFF1E9BFF;
            badgeText = shortenBadge(phaseLabel);
            badgeColor = borderColor;
            timeText = formatMmSs(remainingMs);
            timeColor = Color.WHITE;
            String tgt = targetText != null ? targetText.trim() : "";
            String nxt = nextLabel != null ? nextLabel.trim() : "";
            if (!tgt.isEmpty() && !nxt.isEmpty()) {
                detailText = tgt + " · ▸ " + nxt;
            } else if (!tgt.isEmpty()) {
                detailText = tgt;
            } else if (!nxt.isEmpty()) {
                detailText = "▸ " + nxt;
            } else {
                detailText = "Tap to open";
            }
        }

        bg.setStroke(strokePx, borderColor);
        badge.setText(badgeText);
        badge.setTextColor(badgeColor);
        timeView.setText(timeText);
        timeView.setTextColor(timeColor);
        detailView.setText(detailText);
        detailView.setVisibility(detailText.isEmpty() ? View.GONE : View.VISIBLE);
    }

    void hide() {
        if (root != null && wm != null) {
            try {
                wm.removeViewImmediate(root);
            } catch (Exception ignored) {
            }
        }
        root = null;
        bg = null;
        badge = null;
        timeView = null;
        detailView = null;
    }

    private void attach() {
        LinearLayout bar = new LinearLayout(ctx);
        bar.setOrientation(LinearLayout.HORIZONTAL);
        bar.setGravity(Gravity.CENTER_VERTICAL);
        bar.setPadding(dp(12), dp(8), dp(12), dp(8));

        bg = new GradientDrawable();
        bg.setColor(0xF20D1117);
        bg.setCornerRadius(dp(18));
        bg.setStroke(dp(1), 0xFF1E9BFF);
        bar.setBackground(bg);
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.LOLLIPOP) bar.setElevation(dp(8));

        bar.setOnClickListener(v -> {
            Intent open = new Intent(ctx, MainActivity.class)
                    .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK | Intent.FLAG_ACTIVITY_SINGLE_TOP | Intent.FLAG_ACTIVITY_CLEAR_TOP);
            try {
                ctx.startActivity(open);
            } catch (Exception ignored) {
            }
        });

        badge = new TextView(ctx);
        badge.setTextSize(TypedValue.COMPLEX_UNIT_SP, 11);
        badge.setTypeface(Typeface.DEFAULT_BOLD);
        badge.setPadding(0, 0, dp(7), 0);
        bar.addView(badge);

        timeView = new TextView(ctx);
        timeView.setTextSize(TypedValue.COMPLEX_UNIT_SP, 16);
        timeView.setTypeface(Typeface.MONOSPACE, Typeface.BOLD);
        timeView.setTextColor(Color.WHITE);
        timeView.setPadding(0, 0, dp(8), 0);
        bar.addView(timeView);

        detailView = new TextView(ctx);
        detailView.setTextSize(TypedValue.COMPLEX_UNIT_SP, 12);
        detailView.setTextColor(0xFFCBD5E1);
        detailView.setSingleLine(true);
        detailView.setEllipsize(TextUtils.TruncateAt.END);
        detailView.setMaxWidth(dp(210));
        bar.addView(detailView);

        int type = Build.VERSION.SDK_INT >= Build.VERSION_CODES.O
                ? WindowManager.LayoutParams.TYPE_APPLICATION_OVERLAY
                : WindowManager.LayoutParams.TYPE_PHONE;
        WindowManager.LayoutParams lp = new WindowManager.LayoutParams(
                WindowManager.LayoutParams.WRAP_CONTENT,
                WindowManager.LayoutParams.WRAP_CONTENT,
                type,
                WindowManager.LayoutParams.FLAG_NOT_FOCUSABLE | WindowManager.LayoutParams.FLAG_LAYOUT_IN_SCREEN,
                PixelFormat.TRANSLUCENT);
        lp.gravity = Gravity.TOP | Gravity.CENTER_HORIZONTAL;
        lp.y = dp(28);
        try {
            wm.addView(bar, lp);
            root = bar;
        } catch (Exception e) {
            root = null;
        }
    }

    private static String shortenBadge(String raw) {
        if (raw == null) return "CARDIO";
        String up = raw.trim().toUpperCase();
        if (up.isEmpty()) return "CARDIO";
        if (up.length() <= 9) return up;
        return up.substring(0, 8) + "…";
    }

    private static String formatMmSs(long remainingMs) {
        long sec = Math.max(0L, (remainingMs + 999L) / 1000L);
        return (sec / 60) + ":" + (sec % 60 < 10 ? "0" : "") + (sec % 60);
    }

    private int dp(int v) {
        return Math.round(TypedValue.applyDimension(TypedValue.COMPLEX_UNIT_DIP, v, ctx.getResources().getDisplayMetrics()));
    }
}
