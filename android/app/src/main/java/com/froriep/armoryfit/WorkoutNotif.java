package com.froriep.armoryfit;

import android.app.Notification;
import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.app.PendingIntent;
import android.content.Context;
import android.content.Intent;
import android.os.Build;

import androidx.core.app.NotificationCompat;

/**
 * Shared notification builder for both the baseline workout foreground service (smooth OS
 * chronometer clock) and the top-priority live rest-timer card (live OS countdown + tray actions).
 */
final class WorkoutNotif {
    static final String CHANNEL = "workout";
    static final String REST_CHANNEL = "rest_timer";
    static final String CARDIO_CHANNEL = "cardio_timer";
    static final String SHARE_CHANNEL = "share_build";
    static final int ID = 4242;
    static final int SHARE_ID = 4245;

    private WorkoutNotif() {}

    static void ensureChannel(Context c) {
        if (Build.VERSION.SDK_INT >= 26) {
            NotificationManager nm = c.getSystemService(NotificationManager.class);
            NotificationChannel ch = new NotificationChannel(CHANNEL, "Active workout", NotificationManager.IMPORTANCE_LOW);
            ch.setDescription("Shown while a workout is recording so Bluetooth stays connected with the screen off");
            nm.createNotificationChannel(ch);

            NotificationChannel rest = new NotificationChannel(REST_CHANNEL, "Rest timer", NotificationManager.IMPORTANCE_HIGH);
            rest.setDescription("Keeps your active rest timer pinned at the top of your notification tray");
            rest.setSound(null, null);
            rest.enableVibration(false);
            rest.setLockscreenVisibility(Notification.VISIBILITY_PUBLIC);
            nm.createNotificationChannel(rest);

            NotificationChannel cardio = new NotificationChannel(CARDIO_CHANNEL, "Cardio intervals", NotificationManager.IMPORTANCE_HIGH);
            cardio.setDescription("Shows your live cardio phase countdown and transition heads-ups");
            cardio.setSound(null, null);
            cardio.enableVibration(false);
            cardio.setLockscreenVisibility(Notification.VISIBILITY_PUBLIC);
            nm.createNotificationChannel(cardio);

            NotificationChannel share = new NotificationChannel(SHARE_CHANNEL, "Share exports", NotificationManager.IMPORTANCE_DEFAULT);
            share.setDescription("Shows background highlight share build progress and ready alerts");
            share.setLockscreenVisibility(Notification.VISIBILITY_PUBLIC);
            nm.createNotificationChannel(share);
        }
    }

    private static PendingIntent openAppIntent(Context c) {
        Intent open = new Intent(c, MainActivity.class)
                .setFlags(Intent.FLAG_ACTIVITY_SINGLE_TOP | Intent.FLAG_ACTIVITY_CLEAR_TOP);
        return PendingIntent.getActivity(c, 0, open, PendingIntent.FLAG_IMMUTABLE | PendingIntent.FLAG_UPDATE_CURRENT);
    }

    private static PendingIntent serviceActionIntent(Context c, String action, int deltaSec, int reqCode) {
        Intent i = new Intent(c, WorkoutForegroundService.class).setAction(action);
        if (deltaSec != 0) i.putExtra("deltaSec", deltaSec);
        return PendingIntent.getService(c, reqCode, i, PendingIntent.FLAG_IMMUTABLE | PendingIntent.FLAG_UPDATE_CURRENT);
    }

    static Notification build(Context c, String title, String text, long startEpochMs) {
        NotificationCompat.Builder b = new NotificationCompat.Builder(c, CHANNEL)
                .setSmallIcon(R.drawable.ic_stat_armory)
                .setContentTitle(title)
                .setContentText(text)
                .setOngoing(true)
                .setOnlyAlertOnce(true)
                .setSilent(true)
                .setCategory(NotificationCompat.CATEGORY_WORKOUT)
                .setVisibility(NotificationCompat.VISIBILITY_PUBLIC)
                .setContentIntent(openAppIntent(c))
                .addAction(0, "End", serviceActionIntent(c, WorkoutForegroundService.ACTION_STOP_WORKOUT, 0, 104));
        if (startEpochMs > 0L) {
            b.setWhen(startEpochMs).setShowWhen(true).setUsesChronometer(true);
            if (Build.VERSION.SDK_INT >= 24) b.setChronometerCountDown(false);
        }
        return b.build();
    }

    private static String bpmPrefix(String workoutText) {
        if (workoutText == null || !workoutText.contains("BPM")) return null;
        int sep = workoutText.indexOf(" · ");
        return sep > 0 ? workoutText.substring(0, sep) : workoutText;
    }

    static Notification buildRest(Context c, String label, String workoutText, long endEpochMs, long remainingMs, boolean fired, boolean alertPop) {
        String title = fired
                ? ("GO! Rest complete" + (label != null && !label.isEmpty() ? " · " + label : ""))
                : ("Rest" + (label != null && !label.isEmpty() ? " · " + label : " timer"));
        String bpm = bpmPrefix(workoutText);
        String baseText = fired ? "Next set ready" : "Resting · live timer";
        String text = bpm != null ? (bpm + " · " + (fired ? "Next set ready" : "Resting")) : baseText;

        NotificationCompat.Builder b = new NotificationCompat.Builder(c, REST_CHANNEL)
                .setSmallIcon(R.drawable.ic_stat_armory)
                .setContentTitle(title)
                .setContentText(text)
                .setOngoing(true)
                .setOnlyAlertOnce(!alertPop)
                .setSilent(true)
                .setCategory(NotificationCompat.CATEGORY_STOPWATCH)
                .setPriority(NotificationCompat.PRIORITY_MAX)
                .setVisibility(NotificationCompat.VISIBILITY_PUBLIC)
                .setColor(fired ? 0xFFEF4444 : 0xFF16A34A)
                .setContentIntent(openAppIntent(c))
                .addAction(0, "−15s", serviceActionIntent(c, WorkoutForegroundService.ACTION_REST_ADJUST, -15, 101))
                .addAction(0, "+15s", serviceActionIntent(c, WorkoutForegroundService.ACTION_REST_ADJUST, 15, 102))
                .addAction(0, "Skip", serviceActionIntent(c, WorkoutForegroundService.ACTION_REST_SKIP, 0, 103));

        if (!fired && endEpochMs > System.currentTimeMillis() && remainingMs > 0L) {
            b.setWhen(endEpochMs).setShowWhen(true).setUsesChronometer(true);
            if (Build.VERSION.SDK_INT >= 24) b.setChronometerCountDown(true);
        } else if (fired) {
            b.setWhen(System.currentTimeMillis()).setShowWhen(true).setUsesChronometer(true);
            if (Build.VERSION.SDK_INT >= 24) b.setChronometerCountDown(false);
        }
        return b.build();
    }

    static Notification buildCardio(
            Context c,
            String title,
            String phaseLabel,
            String targetText,
            String nextSummary,
            long segEndEpochMs,
            long remainingMs,
            int phaseColor,
            boolean preWarn,
            boolean complete,
            boolean openGate,
            boolean alertPop
    ) {
        String cleanTitle = (title != null && !title.isEmpty()) ? title : "Armory Fit";
        String notifTitle;
        if (complete) {
            notifTitle = cleanTitle + " · Workout complete";
        } else if (preWarn) {
            notifTitle = "Get ready · " + (nextSummary != null && !nextSummary.isEmpty() ? nextSummary : "Finish");
        } else {
            String p = (phaseLabel != null && !phaseLabel.isEmpty()) ? phaseLabel : "Active";
            notifTitle = cleanTitle + " · " + p;
        }

        StringBuilder body = new StringBuilder();
        if (complete) {
            body.append("Tap to finish & save");
        } else if (openGate) {
            body.append("HR recovery");
            if (targetText != null && !targetText.isEmpty()) body.append(" · ").append(targetText);
        } else {
            if (targetText != null && !targetText.isEmpty()) body.append(targetText);
            if (nextSummary != null && !nextSummary.isEmpty()) {
                if (body.length() > 0) body.append(" · ");
                body.append("Next: ").append(nextSummary);
            }
        }
        if (body.length() == 0) body.append("Tap to return to workout");

        int color = complete ? 0xFF22C55E : preWarn ? 0xFFF59E0B : (phaseColor != 0 ? phaseColor : 0xFF1E9BFF);

        NotificationCompat.Builder b = new NotificationCompat.Builder(c, CARDIO_CHANNEL)
                .setSmallIcon(R.drawable.ic_stat_armory)
                .setContentTitle(notifTitle)
                .setContentText(body.toString())
                .setOngoing(true)
                .setOnlyAlertOnce(!alertPop)
                .setSilent(true)
                .setCategory(NotificationCompat.CATEGORY_WORKOUT)
                .setPriority(NotificationCompat.PRIORITY_MAX)
                .setVisibility(NotificationCompat.VISIBILITY_PUBLIC)
                .setColor(color)
                .setContentIntent(openAppIntent(c))
                .addAction(0, "End", serviceActionIntent(c, WorkoutForegroundService.ACTION_STOP_WORKOUT, 0, 104));

        if (!complete && !openGate && segEndEpochMs > System.currentTimeMillis() && remainingMs > 0L) {
            b.setWhen(segEndEpochMs).setShowWhen(true).setUsesChronometer(true);
            if (Build.VERSION.SDK_INT >= 24) b.setChronometerCountDown(true);
        }
        return b.build();
    }

    static Notification buildShare(Context c, String title, String text, int pct, boolean done) {
        String cleanTitle = (title != null && !title.isEmpty()) ? title : (done ? "Share Ready" : "Building Share");
        String cleanText = (text != null && !text.isEmpty()) ? text : (done ? "Tap to send share link" : "Encoding highlights…");
        int clampedPct = Math.max(0, Math.min(100, pct));
        NotificationCompat.Builder b = new NotificationCompat.Builder(c, SHARE_CHANNEL)
                .setSmallIcon(R.drawable.ic_stat_armory)
                .setContentTitle(cleanTitle)
                .setContentText(cleanText)
                .setOngoing(!done)
                .setAutoCancel(done)
                .setOnlyAlertOnce(!done)
                .setVisibility(NotificationCompat.VISIBILITY_PUBLIC)
                .setColor(done ? 0xFF16A34A : 0xFF1E9BFF)
                .setContentIntent(openAppIntent(c));
        if (!done) {
            b.setSilent(true).setProgress(100, clampedPct, clampedPct <= 0);
        } else {
            b.setProgress(0, 0, false);
        }
        return b.build();
    }
}
