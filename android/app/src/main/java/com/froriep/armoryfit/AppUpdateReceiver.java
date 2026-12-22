package com.froriep.armoryfit;

import android.content.BroadcastReceiver;
import android.content.Context;
import android.content.Intent;
import android.content.SharedPreferences;
import android.content.pm.PackageInstaller;
import android.os.Build;
import android.os.PowerManager;

import com.getcapacitor.JSObject;

/**
 * Receives PackageInstaller commit results (launching the OS confirmation sheet when
 * STATUS_PENDING_USER_ACTION is returned) and MY_PACKAGE_REPLACED after a self-update completes.
 */
public class AppUpdateReceiver extends BroadcastReceiver {
    private static final long SELF_UPDATE_WINDOW_MS = 5L * 60_000L;

    @SuppressWarnings("deprecation")
    private static Intent extractConfirmIntent(Intent intent) {
        if (Build.VERSION.SDK_INT >= 33) {
            return intent.getParcelableExtra(Intent.EXTRA_INTENT, Intent.class);
        }
        return intent.getParcelableExtra(Intent.EXTRA_INTENT);
    }

    @Override
    public void onReceive(Context context, Intent intent) {
        if (intent == null || intent.getAction() == null) return;
        String action = intent.getAction();

        if (AppUpdater.ACTION_INSTALL_STATUS.equals(action)) {
            int status = intent.getIntExtra(PackageInstaller.EXTRA_STATUS, -1);
            String tag = intent.getStringExtra("tag");
            if (tag == null) tag = "";
            String msg = intent.getStringExtra(PackageInstaller.EXTRA_STATUS_MESSAGE);

            if (status == PackageInstaller.STATUS_PENDING_USER_ACTION) {
                Intent confirm = extractConfirmIntent(intent);
                if (confirm != null) {
                    JSObject ev = new JSObject();
                    ev.put("state", "confirm");
                    ev.put("tag", tag);
                    WorkoutServicePlugin.emitAppUpdateState(ev);

                    if (!WorkoutServicePlugin.launchFromForeground(confirm)) {
                        try {
                            confirm.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK);
                            context.startActivity(confirm);
                        } catch (Exception e) {
                            JSObject errEv = new JSObject();
                            errEv.put("state", "error");
                            errEv.put("tag", tag);
                            errEv.put("error", "Could not open Android installer prompt");
                            WorkoutServicePlugin.emitAppUpdateState(errEv);
                        }
                    }
                }
                return;
            }

            SharedPreferences prefs = context.getSharedPreferences(AppUpdater.PREFS, Context.MODE_PRIVATE);
            if (status == PackageInstaller.STATUS_SUCCESS) {
                JSObject ev = new JSObject();
                ev.put("state", "installed");
                ev.put("tag", tag);
                WorkoutServicePlugin.emitAppUpdateState(ev);
            } else if (status == PackageInstaller.STATUS_FAILURE_ABORTED) {
                prefs.edit().remove(AppUpdater.PREF_UPDATE_STARTED_MS).apply();
                JSObject ev = new JSObject();
                ev.put("state", "cancelled");
                ev.put("tag", tag);
                WorkoutServicePlugin.emitAppUpdateState(ev);
            } else {
                prefs.edit().remove(AppUpdater.PREF_UPDATE_STARTED_MS).apply();
                JSObject ev = new JSObject();
                ev.put("state", "error");
                ev.put("tag", tag);
                ev.put("error", friendlyInstallError(status, msg));
                WorkoutServicePlugin.emitAppUpdateState(ev);
            }
            return;
        }

        if (Intent.ACTION_MY_PACKAGE_REPLACED.equals(action)) {
            ArmoryWeekWidgetProvider.refreshAll(context);
            AppUpdater.InstalledVersion installed = AppUpdater.getInstalledVersion(context);
            AppUpdater.cleanupOldApks(context, installed.build);

            SharedPreferences prefs = context.getSharedPreferences(AppUpdater.PREFS, Context.MODE_PRIVATE);
            long startedAt = prefs.getLong(AppUpdater.PREF_UPDATE_STARTED_MS, 0L);
            if (startedAt > 0L && (System.currentTimeMillis() - startedAt) <= SELF_UPDATE_WINDOW_MS) {
                String tag = "v" + installed.versionName;
                String fromTag = prefs.getString(AppUpdater.PREF_UPDATE_PREV_TAG, "");
                if (fromTag == null) fromTag = "";
                prefs.edit()
                        .remove(AppUpdater.PREF_UPDATE_STARTED_MS)
                        .remove(AppUpdater.PREF_UPDATE_TAG)
                        .remove(AppUpdater.PREF_UPDATE_PREV_TAG)
                        .putString(AppUpdater.PREF_JUST_INSTALLED_TAG, tag)
                        .putString(AppUpdater.PREF_JUST_INSTALLED_FROM_TAG, fromTag)
                        .apply();

                AppUpdater.postUpdatedNotif(context, tag, fromTag);

                PowerManager pm = context.getSystemService(PowerManager.class);
                boolean interactive = pm == null || pm.isInteractive();
                if (interactive && RestOverlay.canDraw(context)) {
                    try {
                        Intent relaunch = new Intent(context, MainActivity.class)
                                .setFlags(Intent.FLAG_ACTIVITY_NEW_TASK | Intent.FLAG_ACTIVITY_CLEAR_TOP);
                        context.startActivity(relaunch);
                    } catch (Exception ignored) {
                    }
                }
            }
        }
    }

    private static String friendlyInstallError(int status, String msg) {
        switch (status) {
            case PackageInstaller.STATUS_FAILURE_BLOCKED:
                return "Install blocked by Android — allow installs from Armory Fit or install manually";
            case PackageInstaller.STATUS_FAILURE_CONFLICT:
                return "Package signature conflicts with installed build — uninstall or install via USB once";
            case PackageInstaller.STATUS_FAILURE_INCOMPATIBLE:
                return "Downloaded APK is incompatible with this device";
            case PackageInstaller.STATUS_FAILURE_INVALID:
                return "Downloaded APK is invalid or corrupted";
            case PackageInstaller.STATUS_FAILURE_STORAGE:
                return "Not enough storage space to install update";
            default:
                return (msg != null && !msg.trim().isEmpty()) ? msg.trim() : "Install failed";
        }
    }
}
