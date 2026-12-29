package com.froriep.armoryfit;

import android.content.Context;
import android.content.Intent;
import android.graphics.Canvas;
import android.graphics.Color;
import android.graphics.Paint;
import android.graphics.PixelFormat;
import android.graphics.RectF;
import android.graphics.Typeface;
import android.graphics.drawable.GradientDrawable;
import android.os.Build;
import android.text.TextUtils;
import android.util.DisplayMetrics;
import android.util.TypedValue;
import android.view.Gravity;
import android.view.View;
import android.view.WindowManager;
import android.widget.LinearLayout;
import android.widget.TextView;

import java.util.Locale;

/**
 * Floating always-on-top pill shown while Armory Fit is minimized during a timed cardio session.
 * Shows current phase, live countdown, target watts/speed/RPM, a 5s transition pre-warning, and
 * a live Target Strip matching the phone HUD corridor + needle.
 */
final class CardioOverlay {
    static final double CORRIDOR_RPM = 1.5;
    static final double OVERSHOOT_RPM = 2.5;
    static final double CORRIDOR_WATTS = 10.0;
    static final double OVERSHOOT_WATTS = 25.0;
    static final double CORRIDOR_MPH = 0.2;
    static final double OVERSHOOT_MPH = 0.4;
    static final double SPIN_LOW_CADENCE = 60.0;

    static final class GaugeConfig {
        double corridorRpm = CORRIDOR_RPM;
        double overshootRpm = OVERSHOOT_RPM;
        double corridorWatts = CORRIDOR_WATTS;
        double overshootWatts = OVERSHOOT_WATTS;
        double corridorMph = CORRIDOR_MPH;
        double overshootMph = OVERSHOOT_MPH;
        double spinLowCadence = SPIN_LOW_CADENCE;
    }

    static final int LEVEL_IDLE = 0;
    static final int LEVEL_OK = 1;
    static final int LEVEL_WARN = 2;
    static final int LEVEL_BAD = 3;

    static final class GaugeState {
        boolean visible;
        boolean ramp;
        float zoneLeftPct;
        float zoneWidthPct;
        float hiZoneLeftPct;
        float hiZoneWidthPct;
        float targetMarkPct = -1f;
        float loMarkPct = -1f;
        float hiMarkPct = -1f;
        boolean hasNeedle;
        float needlePct = 50f;
        int level = LEVEL_IDLE;
        String liveText = "";
    }

    private final Context ctx;
    private final WindowManager wm;
    private View root;
    private GradientDrawable bg;
    private TextView badge;
    private TextView timeView;
    private TextView detailView;
    private TextView liveView;
    private TargetStripView targetStrip;

    CardioOverlay(Context ctx) {
        this.ctx = ctx.getApplicationContext();
        this.wm = (WindowManager) this.ctx.getSystemService(Context.WINDOW_SERVICE);
    }

    static GaugeState computeGauge(
            double curRpm,
            int curWatts,
            double curMph,
            boolean curAllOut,
            boolean hasNext,
            double nextRpm,
            int nextWatts,
            double nextMph,
            boolean nextAllOut,
            boolean preWarn,
            boolean complete,
            boolean bikeFresh,
            double liveCad,
            double liveWatts,
            double liveMph
    ) {
        return computeGauge(
                null, curRpm, curWatts, curMph, curAllOut,
                hasNext, null, nextRpm, nextWatts, nextMph, nextAllOut,
                false, false, null,
                preWarn, complete, bikeFresh, liveCad, liveWatts, liveMph
        );
    }

    static GaugeState computeGauge(
            String curKind,
            double curRpm,
            int curWatts,
            double curMph,
            boolean curAllOut,
            boolean hasNext,
            String nextKind,
            double nextRpm,
            int nextWatts,
            double nextMph,
            boolean nextAllOut,
            boolean hasRampUp,
            boolean segRampUp,
            GaugeConfig config,
            boolean preWarn,
            boolean complete,
            boolean bikeFresh,
            double liveCad,
            double liveWatts,
            double liveMph
    ) {
        GaugeState g = new GaugeState();
        if (complete) return g;

        GaugeConfig cfg = config != null ? config : new GaugeConfig();
        double corridorRpm = cfg.corridorRpm > 0.0 ? cfg.corridorRpm : CORRIDOR_RPM;
        double overshootRpm = cfg.overshootRpm > 0.0 ? cfg.overshootRpm : OVERSHOOT_RPM;
        double corridorWatts = cfg.corridorWatts > 0.0 ? cfg.corridorWatts : CORRIDOR_WATTS;
        double overshootWatts = cfg.overshootWatts > 0.0 ? cfg.overshootWatts : OVERSHOOT_WATTS;
        double corridorMph = cfg.corridorMph > 0.0 ? cfg.corridorMph : CORRIDOR_MPH;
        double overshootMph = cfg.overshootMph > 0.0 ? cfg.overshootMph : OVERSHOOT_MPH;
        double spinLowCadence = cfg.spinLowCadence > 0.0 ? cfg.spinLowCadence : SPIN_LOW_CADENCE;

        boolean isRamp = preWarn && hasNext && (hasRampUp
                ? segRampUp
                : isRampUp(curKind, curRpm, curWatts, curMph, nextKind, nextRpm, nextWatts, nextMph));
        if (isRamp) {
            if (nextMph > 0.0) {
                double highTgt = Math.round(nextMph * 10.0) / 10.0;
                boolean hasLow = curMph > 0.0;
                double lowTgt = hasLow ? Math.round(curMph * 10.0) / 10.0 : Math.max(1.5, highTgt - 2.0);
                double span = Math.max(0.8, highTgt - lowTgt);
                double pad = Math.max(0.5, span * 0.28);
                double lo = lowTgt - pad;
                double hi = highTgt + pad;
                float zl = clampPct(lowTgt - corridorMph, lo, hi);
                float zh = clampPct(highTgt + corridorMph, lo, hi);
                float hzl = clampPct(highTgt - corridorMph, lo, hi);
                float hzh = clampPct(highTgt + corridorMph, lo, hi);
                g.visible = true;
                g.ramp = true;
                g.zoneLeftPct = zl;
                g.zoneWidthPct = Math.max(0f, zh - zl);
                g.hiZoneLeftPct = hzl;
                g.hiZoneWidthPct = Math.max(0f, hzh - hzl);
                g.loMarkPct = clampPct(lowTgt, lo, hi);
                g.hiMarkPct = clampPct(highTgt, lo, hi);
                g.targetMarkPct = -1f;
                g.hasNeedle = bikeFresh;
                g.needlePct = bikeFresh ? clampPct(liveMph, lo, hi) : 50f;
                g.liveText = bikeFresh ? String.format(Locale.US, "%.1f mph", liveMph) : "";
                if (!bikeFresh) {
                    g.level = LEVEL_IDLE;
                } else if (liveMph >= highTgt - corridorMph || (hasLow && liveMph > lowTgt + corridorMph)) {
                    g.level = LEVEL_OK;
                } else {
                    g.level = liveMph < 0.4 ? LEVEL_WARN : LEVEL_OK;
                }
                return g;
            }
            if (nextWatts > 0) {
                double highTgt = nextWatts;
                boolean hasLow = curWatts > 0;
                double lowTgt = hasLow ? curWatts : Math.max(50.0, highTgt - 100.0);
                double span = Math.max(30.0, highTgt - lowTgt);
                double pad = Math.max(20.0, Math.round(span * 0.28));
                double lo = lowTgt - pad;
                double hi = highTgt + pad;
                float zl = clampPct(lowTgt - corridorWatts, lo, hi);
                float zh = clampPct(highTgt + corridorWatts, lo, hi);
                float hzl = clampPct(highTgt - corridorWatts, lo, hi);
                float hzh = clampPct(highTgt + corridorWatts, lo, hi);
                g.visible = true;
                g.ramp = true;
                g.zoneLeftPct = zl;
                g.zoneWidthPct = Math.max(0f, zh - zl);
                g.hiZoneLeftPct = hzl;
                g.hiZoneWidthPct = Math.max(0f, hzh - hzl);
                g.loMarkPct = clampPct(lowTgt, lo, hi);
                g.hiMarkPct = clampPct(highTgt, lo, hi);
                g.targetMarkPct = -1f;
                g.hasNeedle = bikeFresh;
                g.needlePct = bikeFresh ? clampPct(liveWatts, lo, hi) : 50f;
                g.liveText = bikeFresh ? (Math.round(liveWatts) + " W") : "";
                if (!bikeFresh) {
                    g.level = LEVEL_IDLE;
                } else if (liveCad > 0 && liveCad < 10.0) {
                    g.level = LEVEL_WARN;
                } else {
                    g.level = LEVEL_OK;
                }
                return g;
            }
            if (nextRpm > 0.0) {
                double highTgt = Math.round(nextRpm);
                boolean hasLow = curRpm > 0.0;
                double lowTgt = hasLow ? Math.round(curRpm) : Math.max(25.0, Math.min(35.0, highTgt - 15.0));
                double span = Math.max(8.0, highTgt - lowTgt);
                double pad = Math.max(5.0, Math.round(span * 0.28));
                double lo = lowTgt - pad;
                double hi = nextAllOut ? highTgt + Math.max(12.0, pad) : highTgt + pad;
                float zl = clampPct(lowTgt - corridorRpm, lo, hi);
                float zh = nextAllOut ? 100f : clampPct(highTgt + corridorRpm, lo, hi);
                float hzl = nextAllOut ? clampPct(highTgt, lo, hi) : clampPct(highTgt - corridorRpm, lo, hi);
                float hzh = nextAllOut ? 100f : clampPct(highTgt + corridorRpm, lo, hi);
                g.visible = true;
                g.ramp = true;
                g.zoneLeftPct = zl;
                g.zoneWidthPct = Math.max(0f, zh - zl);
                g.hiZoneLeftPct = hzl;
                g.hiZoneWidthPct = Math.max(0f, hzh - hzl);
                g.loMarkPct = clampPct(lowTgt, lo, hi);
                g.hiMarkPct = clampPct(highTgt, lo, hi);
                g.targetMarkPct = -1f;
                g.hasNeedle = bikeFresh;
                g.needlePct = bikeFresh ? clampPct(liveCad, lo, hi) : 50f;
                g.liveText = bikeFresh ? (Math.round(liveCad) + " RPM") : "";
                if (!bikeFresh) {
                    g.level = LEVEL_IDLE;
                } else if (liveCad < 5.0 || (hasLow && liveCad < lowTgt - corridorRpm && liveCad < highTgt - corridorRpm)) {
                    g.level = LEVEL_WARN;
                } else {
                    g.level = LEVEL_OK;
                }
                return g;
            }
        }

        if (curMph <= 0.0 && curWatts <= 0 && curRpm <= 0.0) {
            return g;
        }

        g.visible = true;
        g.ramp = false;
        g.hasNeedle = bikeFresh;

        if (curMph > 0.0) {
            double lo = curMph - 1.5;
            double hi = curMph + 1.5;
            float zl = clampPct(curMph - corridorMph, lo, hi);
            float zh = clampPct(curMph + corridorMph, lo, hi);
            g.zoneLeftPct = zl;
            g.zoneWidthPct = Math.max(0f, zh - zl);
            g.targetMarkPct = 50f;
            g.needlePct = bikeFresh ? clampPct(liveMph, lo, hi) : 50f;
            g.liveText = bikeFresh ? String.format(Locale.US, "%.1f mph", liveMph) : "";
            if (!bikeFresh) {
                g.level = LEVEL_IDLE;
            } else {
                double diff = liveMph - curMph;
                if (Math.abs(diff) <= corridorMph) g.level = LEVEL_OK;
                else if (diff > overshootMph) g.level = LEVEL_BAD;
                else g.level = LEVEL_WARN;
            }
            return g;
        }

        if (curWatts > 0) {
            double lo = curWatts - 40.0;
            double hi = curWatts + 40.0;
            float zl = clampPct(curWatts - corridorWatts, lo, hi);
            float zh = clampPct(curWatts + corridorWatts, lo, hi);
            g.zoneLeftPct = zl;
            g.zoneWidthPct = Math.max(0f, zh - zl);
            g.targetMarkPct = 50f;
            g.needlePct = bikeFresh ? clampPct(liveWatts, lo, hi) : 50f;
            g.liveText = bikeFresh ? (Math.round(liveWatts) + " W") : "";
            if (!bikeFresh) {
                g.level = LEVEL_IDLE;
            } else if (liveWatts > curWatts + overshootWatts) {
                g.level = LEVEL_BAD;
            } else if (liveCad > 0.0 && liveCad < 10.0) {
                g.level = LEVEL_WARN;
            } else if ((curKind == null || "work".equals(curKind)) && liveCad > 0.0 && liveCad < spinLowCadence) {
                g.level = LEVEL_WARN;
            } else if (Math.abs(liveWatts - curWatts) <= corridorWatts) {
                g.level = LEVEL_OK;
            } else {
                g.level = LEVEL_WARN;
            }
            return g;
        }

        double lo = curAllOut ? curRpm - 15.0 : curRpm - 10.0;
        double hi = curAllOut ? curRpm + 25.0 : curRpm + 10.0;
        float zl = curAllOut ? clampPct(curRpm, lo, hi) : clampPct(curRpm - corridorRpm, lo, hi);
        float zh = curAllOut ? 100f : clampPct(curRpm + corridorRpm, lo, hi);
        g.zoneLeftPct = zl;
        g.zoneWidthPct = Math.max(0f, zh - zl);
        g.targetMarkPct = curAllOut ? zl : 50f;
        g.needlePct = bikeFresh ? clampPct(liveCad, lo, hi) : 50f;
        g.liveText = bikeFresh ? (Math.round(liveCad) + " RPM") : "";
        if (!bikeFresh) {
            g.level = LEVEL_IDLE;
        } else if (curAllOut) {
            g.level = liveCad >= curRpm ? LEVEL_OK : LEVEL_WARN;
        } else {
            double diff = liveCad - curRpm;
            if (Math.abs(diff) <= corridorRpm) g.level = LEVEL_OK;
            else if (diff > overshootRpm) g.level = LEVEL_BAD;
            else g.level = LEVEL_WARN;
        }
        return g;
    }

    private static boolean isRampUp(
            String curKind, double curRpm, int curWatts, double curMph,
            String nextKind, double nextRpm, int nextWatts, double nextMph
    ) {
        boolean curEffort = "work".equals(curKind) || "steady".equals(curKind);
        boolean nextRecovery = "rest".equals(nextKind) || "float".equals(nextKind) || "cooldown".equals(nextKind);
        if (curEffort && nextRecovery) return false;
        if (curMph > 0.0 || nextMph > 0.0) {
            if (nextMph <= 0.0) return false;
            if (curMph <= 0.0) return true;
            return nextMph > curMph;
        }
        if (curWatts > 0 || nextWatts > 0) {
            if (nextWatts <= 0) return false;
            if (curWatts <= 0) return true;
            return nextWatts > curWatts;
        }
        if (nextRpm <= 0.0) return false;
        if (curRpm <= 0.0) return true;
        return nextRpm > curRpm;
    }

    private static float clampPct(double v, double lo, double hi) {
        double pct = ((v - lo) / Math.max(0.001, hi - lo)) * 100.0;
        return (float) Math.min(100.0, Math.max(0.0, pct));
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
            boolean complete,
            GaugeState gauge,
            int liveHr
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
            timeText = liveHr > 0 ? (liveHr + "♥") : "HR";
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

        boolean showStrip = !complete && gauge != null && gauge.visible;
        if (showStrip && gauge.liveText != null && !gauge.liveText.isEmpty()) {
            liveView.setText(gauge.liveText);
            int liveColor = gauge.level == LEVEL_OK
                    ? 0xFF4ADE80
                    : gauge.level == LEVEL_BAD
                    ? 0xFFF87171
                    : gauge.level == LEVEL_WARN
                    ? 0xFFFBBF24
                    : 0xFFE2E8F0;
            liveView.setTextColor(liveColor);
            liveView.setVisibility(View.VISIBLE);
        } else {
            liveView.setVisibility(View.GONE);
        }

        targetStrip.setVisibility(showStrip ? View.VISIBLE : View.GONE);
        if (showStrip) {
            targetStrip.update(gauge);
        }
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
        liveView = null;
        targetStrip = null;
    }

    private void attach() {
        LinearLayout rootCol = new LinearLayout(ctx);
        rootCol.setOrientation(LinearLayout.VERTICAL);
        rootCol.setPadding(dp(12), dp(7), dp(12), dp(8));

        bg = new GradientDrawable();
        bg.setColor(0xF20D1117);
        bg.setCornerRadius(dp(18));
        bg.setStroke(dp(1), 0xFF1E9BFF);
        rootCol.setBackground(bg);
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.LOLLIPOP) rootCol.setElevation(dp(8));

        rootCol.setOnClickListener(v -> {
            Intent open = new Intent(ctx, MainActivity.class)
                    .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK | Intent.FLAG_ACTIVITY_SINGLE_TOP | Intent.FLAG_ACTIVITY_CLEAR_TOP);
            try {
                ctx.startActivity(open);
            } catch (Exception ignored) {
            }
        });

        LinearLayout topRow = new LinearLayout(ctx);
        topRow.setOrientation(LinearLayout.HORIZONTAL);
        topRow.setGravity(Gravity.CENTER_VERTICAL);

        badge = new TextView(ctx);
        badge.setTextSize(TypedValue.COMPLEX_UNIT_SP, 11);
        badge.setTypeface(Typeface.DEFAULT_BOLD);
        badge.setPadding(0, 0, dp(6), 0);
        topRow.addView(badge);

        timeView = new TextView(ctx);
        timeView.setTextSize(TypedValue.COMPLEX_UNIT_SP, 15);
        timeView.setTypeface(Typeface.MONOSPACE, Typeface.BOLD);
        timeView.setTextColor(Color.WHITE);
        timeView.setPadding(0, 0, dp(7), 0);
        topRow.addView(timeView);

        detailView = new TextView(ctx);
        detailView.setTextSize(TypedValue.COMPLEX_UNIT_SP, 12);
        detailView.setTextColor(0xFFCBD5E1);
        detailView.setSingleLine(true);
        detailView.setEllipsize(TextUtils.TruncateAt.END);
        LinearLayout.LayoutParams detailLp = new LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f);
        topRow.addView(detailView, detailLp);

        liveView = new TextView(ctx);
        liveView.setTextSize(TypedValue.COMPLEX_UNIT_SP, 12);
        liveView.setTypeface(Typeface.MONOSPACE, Typeface.BOLD);
        liveView.setTextColor(0xFF4ADE80);
        liveView.setSingleLine(true);
        liveView.setPadding(dp(7), 0, 0, 0);
        liveView.setVisibility(View.GONE);
        topRow.addView(liveView);

        rootCol.addView(topRow, new LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT,
                LinearLayout.LayoutParams.WRAP_CONTENT));

        targetStrip = new TargetStripView(ctx);
        LinearLayout.LayoutParams stripLp = new LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT,
                dp(18));
        stripLp.topMargin = dp(5);
        targetStrip.setVisibility(View.GONE);
        rootCol.addView(targetStrip, stripLp);

        DisplayMetrics dm = ctx.getResources().getDisplayMetrics();
        int pillW = Math.min(dp(328), Math.max(dp(260), dm.widthPixels - dp(24)));

        int type = Build.VERSION.SDK_INT >= Build.VERSION_CODES.O
                ? WindowManager.LayoutParams.TYPE_APPLICATION_OVERLAY
                : WindowManager.LayoutParams.TYPE_PHONE;
        WindowManager.LayoutParams lp = new WindowManager.LayoutParams(
                pillW,
                WindowManager.LayoutParams.WRAP_CONTENT,
                type,
                WindowManager.LayoutParams.FLAG_NOT_FOCUSABLE | WindowManager.LayoutParams.FLAG_LAYOUT_IN_SCREEN,
                PixelFormat.TRANSLUCENT);
        lp.gravity = Gravity.TOP | Gravity.CENTER_HORIZONTAL;
        lp.y = dp(28);
        try {
            wm.addView(rootCol, lp);
            root = rootCol;
        } catch (Exception e) {
            root = null;
        }
    }

    private static final class TargetStripView extends View {
        private final Paint trackFillPaint = new Paint(Paint.ANTI_ALIAS_FLAG);
        private final Paint trackStrokePaint = new Paint(Paint.ANTI_ALIAS_FLAG);
        private final Paint zoneFillPaint = new Paint(Paint.ANTI_ALIAS_FLAG);
        private final Paint zoneStrokePaint = new Paint(Paint.ANTI_ALIAS_FLAG);
        private final Paint rampBridgePaint = new Paint(Paint.ANTI_ALIAS_FLAG);
        private final Paint tickPaint = new Paint(Paint.ANTI_ALIAS_FLAG);
        private final Paint needlePaint = new Paint(Paint.ANTI_ALIAS_FLAG);
        private final RectF trackRect = new RectF();
        private final RectF zoneRect = new RectF();
        private final RectF hiZoneRect = new RectF();
        private final RectF needleRect = new RectF();
        private final float density;
        private GaugeState state;

        TargetStripView(Context ctx) {
            super(ctx);
            density = ctx.getResources().getDisplayMetrics().density;

            trackFillPaint.setStyle(Paint.Style.FILL);
            trackFillPaint.setColor(0xFF1E293B);

            trackStrokePaint.setStyle(Paint.Style.STROKE);
            trackStrokePaint.setColor(0xFF334155);
            trackStrokePaint.setStrokeWidth(Math.max(1f, density));

            zoneFillPaint.setStyle(Paint.Style.FILL);
            zoneFillPaint.setColor(0x8822C55E);

            zoneStrokePaint.setStyle(Paint.Style.STROKE);
            zoneStrokePaint.setColor(0xDD4ADE80);
            zoneStrokePaint.setStrokeWidth(Math.max(1.5f, density * 1.5f));

            rampBridgePaint.setStyle(Paint.Style.FILL);
            rampBridgePaint.setColor(0x4422D3EE);

            tickPaint.setStyle(Paint.Style.FILL);
            needlePaint.setStyle(Paint.Style.FILL);
        }

        void update(GaugeState next) {
            this.state = next;
            invalidate();
        }

        @Override
        protected void onDraw(Canvas canvas) {
            super.onDraw(canvas);
            if (state == null || !state.visible) return;
            int w = getWidth();
            int h = getHeight();
            if (w <= 0 || h <= 0) return;

            float padX = density * 2f;
            float padY = density * 3f;
            float trackW = Math.max(1f, w - padX * 2f);
            float trackH = Math.max(2f, h - padY * 2f);
            float rad = trackH / 2f;

            trackRect.set(padX, padY, w - padX, h - padY);
            canvas.drawRoundRect(trackRect, rad, rad, trackFillPaint);
            canvas.drawRoundRect(trackRect, rad, rad, trackStrokePaint);

            if (state.ramp) {
                float bl = padX + (state.zoneLeftPct / 100f) * trackW;
                float br = padX + ((state.zoneLeftPct + state.zoneWidthPct) / 100f) * trackW;
                if (br > bl) {
                    zoneRect.set(bl, padY, br, h - padY);
                    canvas.drawRoundRect(zoneRect, rad, rad, rampBridgePaint);
                }
                float hl = padX + (state.hiZoneLeftPct / 100f) * trackW;
                float hr = padX + ((state.hiZoneLeftPct + state.hiZoneWidthPct) / 100f) * trackW;
                if (hr > hl) {
                    hiZoneRect.set(hl, padY, hr, h - padY);
                    zoneFillPaint.setColor(0x9422C55E);
                    canvas.drawRoundRect(hiZoneRect, rad, rad, zoneFillPaint);
                    canvas.drawRoundRect(hiZoneRect, rad, rad, zoneStrokePaint);
                }
                if (state.loMarkPct >= 0f) {
                    float lx = padX + (state.loMarkPct / 100f) * trackW;
                    tickPaint.setColor(0xCC94A3B8);
                    canvas.drawRect(lx - density, padY - density, lx + density, h - padY + density, tickPaint);
                }
                if (state.hiMarkPct >= 0f) {
                    float hx = padX + (state.hiMarkPct / 100f) * trackW;
                    tickPaint.setColor(0xFF4ADE80);
                    canvas.drawRect(hx - density, padY - density, hx + density, h - padY + density, tickPaint);
                }
            } else {
                float zl = padX + (state.zoneLeftPct / 100f) * trackW;
                float zr = padX + ((state.zoneLeftPct + state.zoneWidthPct) / 100f) * trackW;
                if (zr > zl) {
                    zoneRect.set(zl, padY, zr, h - padY);
                    zoneFillPaint.setColor(0x8822C55E);
                    canvas.drawRoundRect(zoneRect, rad, rad, zoneFillPaint);
                    canvas.drawRoundRect(zoneRect, rad, rad, zoneStrokePaint);
                }
                if (state.targetMarkPct >= 0f) {
                    float tx = padX + (state.targetMarkPct / 100f) * trackW;
                    tickPaint.setColor(0x66FFFFFF);
                    canvas.drawRect(tx - density, padY - density, tx + density, h - padY + density, tickPaint);
                }
            }

            if (state.hasNeedle) {
                float halfN = density * 2f;
                float nx = padX + (state.needlePct / 100f) * trackW;
                nx = Math.max(padX + halfN, Math.min(w - padX - halfN, nx));
                needlePaint.setColor(
                        state.level == LEVEL_BAD
                                ? 0xFFEF4444
                                : state.level == LEVEL_WARN
                                ? 0xFFF59E0B
                                : Color.WHITE);
                needleRect.set(nx - halfN, density, nx + halfN, h - density);
                canvas.drawRoundRect(needleRect, halfN, halfN, needlePaint);
            }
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
