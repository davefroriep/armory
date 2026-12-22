package com.froriep.armoryfit;

import android.app.Activity;
import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.app.PendingIntent;
import android.content.Context;
import android.content.Intent;
import android.content.SharedPreferences;
import android.content.pm.PackageInfo;
import android.content.pm.PackageInstaller;
import android.content.pm.PackageManager;
import android.net.Uri;
import android.os.Build;
import android.provider.Settings;

import androidx.core.app.NotificationCompat;
import androidx.core.content.FileProvider;

import com.getcapacitor.JSObject;

import org.json.JSONArray;
import org.json.JSONObject;

import java.io.ByteArrayOutputStream;
import java.io.File;
import java.io.FileInputStream;
import java.io.FileOutputStream;
import java.io.InputStream;
import java.io.OutputStream;
import java.net.HttpURLConnection;
import java.net.URL;
import java.nio.charset.StandardCharsets;
import java.util.concurrent.atomic.AtomicBoolean;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

/**
 * Checks GitHub Releases for a newer Armory Fit APK, streams it to internal cache with progress,
 * verifies package/versionCode integrity, and installs via PackageInstaller.Session (with
 * USER_ACTION_NOT_REQUIRED when permitted) or FileProvider ACTION_VIEW fallback.
 */
final class AppUpdater {
    static final String LATEST_RELEASE_URL = "https://github.com/davefroriep/armory/releases/latest";
    static final String LATEST_API_URL = "https://api.github.com/repos/davefroriep/armory/releases/latest";
    static final String APK_DOWNLOAD_TEMPLATE = "https://github.com/davefroriep/armory/releases/download/%s/armory-fit.apk";
    static final String ACTION_INSTALL_STATUS = "com.froriep.armoryfit.ACTION_APP_UPDATE_STATUS";
    static final String ACTION_OPEN_WHATS_NEW = "com.froriep.armoryfit.ACTION_OPEN_WHATS_NEW";
    static final String EXTRA_WHATS_NEW_TAG = "whats_new_tag";
    static final String EXTRA_WHATS_NEW_FROM_TAG = "whats_new_from_tag";

    static final String PREFS = "armory_prefs";
    static final String PREF_UPDATE_TAG = "self_update_tag";
    static final String PREF_UPDATE_PREV_TAG = "self_update_prev_tag";
    static final String PREF_UPDATE_STARTED_MS = "self_update_started_ms";
    static final String PREF_JUST_INSTALLED_TAG = "self_update_just_installed_tag";
    static final String PREF_JUST_INSTALLED_FROM_TAG = "self_update_just_installed_from_tag";
    static final String PREF_PENDING_WHATS_NEW_TAG = "pending_whats_new_tag";
    static final String PREF_PENDING_WHATS_NEW_FROM_TAG = "pending_whats_new_from_tag";

    private static final String NOTIF_CHANNEL = "app_updates";
    private static final int NOTIF_ID = 4249;
    private static final long MIN_APK_BYTES = 500_000L;
    private static final long STALE_PART_MS = 2L * 3600_000L;
    private static final Pattern TAG_PATTERN = Pattern.compile("v?(\\d+)\\.(\\d+)");
    private static final Pattern RELEASE_REDIRECT_PATTERN = Pattern.compile("/releases/tag/(v\\d+\\.\\d+)");

    private static final AtomicBoolean downloading = new AtomicBoolean(false);

    interface ProgressListener {
        void onProgress(String tag, long bytesRead, long totalBytes, int pct);
    }

    static final class InstalledVersion {
        final int major;
        final int build;
        final String versionName;

        InstalledVersion(int major, int build, String versionName) {
            this.major = major;
            this.build = build;
            this.versionName = versionName;
        }

        String tag() {
            return "v" + major + "." + build;
        }
    }

    private AppUpdater() {}

    static int[] parseVersionParts(String raw) {
        if (raw == null) return null;
        Matcher m = TAG_PATTERN.matcher(raw.trim());
        if (!m.find()) return null;
        try {
            int major = Integer.parseInt(m.group(1));
            int build = Integer.parseInt(m.group(2));
            return new int[] { major, build };
        } catch (NumberFormatException e) {
            return null;
        }
    }

    static boolean isNewer(int rMajor, int rBuild, int lMajor, int lBuild) {
        return rMajor > lMajor || (rMajor == lMajor && rBuild > lBuild);
    }

    static InstalledVersion getInstalledVersion(Context ctx) {
        try {
            PackageInfo pi = ctx.getPackageManager().getPackageInfo(ctx.getPackageName(), 0);
            long code = Build.VERSION.SDK_INT >= 28 ? pi.getLongVersionCode() : pi.versionCode;
            String vName = pi.versionName != null ? pi.versionName : ("0." + code);
            int[] parts = parseVersionParts(vName);
            int major = parts != null ? parts[0] : 0;
            int build = code > 0 ? (int) code : (parts != null ? parts[1] : 0);
            return new InstalledVersion(major, build, vName);
        } catch (Exception e) {
            return new InstalledVersion(0, 0, "0.0");
        }
    }

    private static File updatesDir(Context ctx) {
        File dir = new File(ctx.getCacheDir(), "updates");
        if (!dir.exists()) {
            //noinspection ResultOfMethodCallIgnored
            dir.mkdirs();
        }
        return dir;
    }

    private static String safeTag(String tag) {
        return tag != null ? tag.replaceAll("[^A-Za-z0-9._-]", "") : "latest";
    }

    private static File apkFileForTag(Context ctx, String tag) {
        return new File(updatesDir(ctx), "armory-fit-" + safeTag(tag) + ".apk");
    }

    static void cleanupOldApks(Context ctx, int currentBuild) {
        File dir = new File(ctx.getCacheDir(), "updates");
        if (!dir.exists()) return;
        File[] files = dir.listFiles();
        if (files == null) return;
        long now = System.currentTimeMillis();
        for (File f : files) {
            String name = f.getName();
            if (name.endsWith(".part")) {
                if (now - f.lastModified() > STALE_PART_MS) {
                    //noinspection ResultOfMethodCallIgnored
                    f.delete();
                }
                continue;
            }
            if (name.endsWith(".apk")) {
                int[] parts = parseVersionParts(name);
                if (parts == null || parts[1] <= currentBuild) {
                    //noinspection ResultOfMethodCallIgnored
                    f.delete();
                }
            }
        }
    }

    static boolean verifyApk(Context ctx, File apkFile, int minBuild) {
        if (apkFile == null || !apkFile.isFile() || apkFile.length() < MIN_APK_BYTES) return false;
        try {
            PackageInfo archive = ctx.getPackageManager().getPackageArchiveInfo(apkFile.getAbsolutePath(), 0);
            if (archive == null) return false;
            if (!ctx.getPackageName().equals(archive.packageName)) return false;
            long archiveCode = Build.VERSION.SDK_INT >= 28 ? archive.getLongVersionCode() : archive.versionCode;
            return archiveCode >= minBuild;
        } catch (Exception e) {
            return false;
        }
    }

    static boolean canRequestInstalls(Context ctx) {
        return Build.VERSION.SDK_INT < 26 || ctx.getPackageManager().canRequestPackageInstalls();
    }

    static JSObject checkLatest(Context ctx) {
        InstalledVersion installed = getInstalledVersion(ctx);
        cleanupOldApks(ctx, installed.build);

        SharedPreferences prefs = ctx.getSharedPreferences(PREFS, Context.MODE_PRIVATE);
        String justInstalledTag = prefs.getString(PREF_JUST_INSTALLED_TAG, "");
        String justInstalledFromTag = prefs.getString(PREF_JUST_INSTALLED_FROM_TAG, "");
        if ((justInstalledTag != null && !justInstalledTag.isEmpty())
                || (justInstalledFromTag != null && !justInstalledFromTag.isEmpty())) {
            prefs.edit()
                    .remove(PREF_JUST_INSTALLED_TAG)
                    .remove(PREF_JUST_INSTALLED_FROM_TAG)
                    .apply();
        }

        JSObject ret = new JSObject();
        ret.put("currentTag", installed.tag());
        ret.put("currentBuild", installed.build);
        ret.put("canInstall", canRequestInstalls(ctx));
        if (justInstalledTag != null && !justInstalledTag.isEmpty()) {
            ret.put("justInstalledTag", justInstalledTag);
        }
        if (justInstalledFromTag != null && !justInstalledFromTag.isEmpty()) {
            ret.put("justInstalledFromTag", justInstalledFromTag);
        }

        String latestTag = null;
        String apkUrl = null;
        String lastErr = null;

        // Primary check: lightweight HEAD redirect on github.com/releases/latest (no API rate limit).
        HttpURLConnection conn = null;
        try {
            conn = (HttpURLConnection) new URL(LATEST_RELEASE_URL).openConnection();
            conn.setRequestMethod("HEAD");
            conn.setInstanceFollowRedirects(false);
            conn.setConnectTimeout(5000);
            conn.setReadTimeout(8000);
            conn.setRequestProperty("User-Agent", "ArmoryFit-Updater/1.0");
            int code = conn.getResponseCode();
            if (code >= 300 && code < 400) {
                String loc = conn.getHeaderField("Location");
                if (loc != null) {
                    Matcher m = RELEASE_REDIRECT_PATTERN.matcher(loc);
                    if (m.find()) {
                        latestTag = m.group(1);
                        apkUrl = String.format(APK_DOWNLOAD_TEMPLATE, latestTag);
                    }
                }
            } else {
                lastErr = "HTTP " + code;
            }
        } catch (Exception e) {
            lastErr = e.getMessage();
        } finally {
            if (conn != null) conn.disconnect();
        }

        // Fallback: GitHub Releases JSON API if HEAD redirect wasn't matched.
        if (latestTag == null) {
            HttpURLConnection apiConn = null;
            try {
                apiConn = (HttpURLConnection) new URL(LATEST_API_URL).openConnection();
                apiConn.setRequestMethod("GET");
                apiConn.setConnectTimeout(5000);
                apiConn.setReadTimeout(8000);
                apiConn.setRequestProperty("User-Agent", "ArmoryFit-Updater/1.0");
                apiConn.setRequestProperty("Accept", "application/vnd.github+json");
                int code = apiConn.getResponseCode();
                if (code >= 200 && code < 300) {
                    String body = readUtf8(apiConn.getInputStream());
                    JSONObject json = new JSONObject(body);
                    String tagName = json.optString("tag_name", "").trim();
                    if (!tagName.isEmpty()) {
                        latestTag = tagName;
                        JSONArray assets = json.optJSONArray("assets");
                        if (assets != null) {
                            for (int i = 0; i < assets.length(); i++) {
                                JSONObject a = assets.optJSONObject(i);
                                if (a == null) continue;
                                String name = a.optString("name", "");
                                String dl = a.optString("browser_download_url", "");
                                if ("armory-fit.apk".equals(name) && !dl.isEmpty()) {
                                    apkUrl = dl;
                                    break;
                                }
                            }
                        }
                        if (apkUrl == null) {
                            apkUrl = String.format(APK_DOWNLOAD_TEMPLATE, latestTag);
                        }
                    }
                } else {
                    lastErr = "HTTP " + code;
                }
            } catch (Exception e) {
                lastErr = e.getMessage();
            } finally {
                if (apiConn != null) apiConn.disconnect();
            }
        }

        if (latestTag == null) {
            ret.put("ok", false);
            ret.put("updateAvailable", false);
            ret.put("error", lastErr != null && !lastErr.isEmpty() ? lastErr : "Unable to reach GitHub releases");
            return ret;
        }

        int[] remoteParts = parseVersionParts(latestTag);
        if (remoteParts == null) {
            ret.put("ok", false);
            ret.put("updateAvailable", false);
            ret.put("latestTag", latestTag);
            ret.put("error", "Unrecognized release tag: " + latestTag);
            return ret;
        }

        int rMajor = remoteParts[0];
        int rBuild = remoteParts[1];
        boolean updateAvailable = isNewer(rMajor, rBuild, installed.major, installed.build);

        ret.put("ok", true);
        ret.put("latestTag", latestTag);
        ret.put("latestBuild", rBuild);
        ret.put("updateAvailable", updateAvailable);
        ret.put("apkUrl", apkUrl);

        if (updateAvailable) {
            File cached = apkFileForTag(ctx, latestTag);
            if (verifyApk(ctx, cached, rBuild)) {
                ret.put("cachedPath", cached.getAbsolutePath());
            } else if (cached.exists()) {
                //noinspection ResultOfMethodCallIgnored
                cached.delete();
            }
        }
        return ret;
    }

    static JSObject downloadApk(Context ctx, String apkUrl, String tag, int expectedBuild, ProgressListener cb) {
        JSObject ret = new JSObject();
        ret.put("tag", tag);
        if (apkUrl == null || apkUrl.trim().isEmpty()) {
            ret.put("ok", false);
            ret.put("error", "Missing APK download URL");
            return ret;
        }

        InstalledVersion installed = getInstalledVersion(ctx);
        int minBuild = Math.max(expectedBuild, installed.build + 1);
        File target = apkFileForTag(ctx, tag);
        if (verifyApk(ctx, target, minBuild)) {
            if (cb != null) cb.onProgress(tag, target.length(), target.length(), 100);
            ret.put("ok", true);
            ret.put("path", target.getAbsolutePath());
            ret.put("bytes", target.length());
            return ret;
        }

        if (!downloading.compareAndSet(false, true)) {
            ret.put("ok", false);
            ret.put("error", "Download already in progress");
            return ret;
        }

        File part = new File(updatesDir(ctx), "armory-fit-" + safeTag(tag) + ".apk.part");
        HttpURLConnection conn = null;
        try {
            String curUrl = apkUrl.trim();
            int code = 0;
            for (int hop = 0; hop < 6; hop++) {
                conn = (HttpURLConnection) new URL(curUrl).openConnection();
                conn.setRequestMethod("GET");
                conn.setInstanceFollowRedirects(false);
                conn.setConnectTimeout(10_000);
                conn.setReadTimeout(20_000);
                conn.setRequestProperty("User-Agent", "ArmoryFit-Updater/1.0");
                code = conn.getResponseCode();
                if (code == 301 || code == 302 || code == 303 || code == 307 || code == 308) {
                    String next = conn.getHeaderField("Location");
                    conn.disconnect();
                    conn = null;
                    if (next == null || next.isEmpty()) {
                        throw new IllegalStateException("Redirect without Location header");
                    }
                    curUrl = new URL(new URL(curUrl), next).toString();
                    continue;
                }
                break;
            }
            if (conn == null || code < 200 || code >= 300) {
                throw new IllegalStateException("Download failed (HTTP " + code + ")");
            }

            long total = conn.getContentLengthLong();
            if (part.exists()) {
                //noinspection ResultOfMethodCallIgnored
                part.delete();
            }

            long readTotal = 0L;
            long lastEmitMs = 0L;
            int lastPct = -1;
            try (InputStream in = conn.getInputStream();
                 OutputStream out = new FileOutputStream(part, false)) {
                byte[] buf = new byte[32768];
                int n;
                while ((n = in.read(buf)) >= 0) {
                    if (n == 0) continue;
                    out.write(buf, 0, n);
                    readTotal += n;
                    if (cb != null) {
                        int pct = total > 0 ? (int) Math.min(100L, (readTotal * 100L) / total) : -1;
                        long now = System.currentTimeMillis();
                        if (now - lastEmitMs >= 150L || (pct >= 0 && pct - lastPct >= 2)) {
                            lastEmitMs = now;
                            lastPct = pct;
                            cb.onProgress(tag, readTotal, total, pct);
                        }
                    }
                }
                out.flush();
            }

            if (target.exists()) {
                //noinspection ResultOfMethodCallIgnored
                target.delete();
            }
            if (!part.renameTo(target)) {
                throw new IllegalStateException("Failed to finalize downloaded APK");
            }
            if (!verifyApk(ctx, target, minBuild)) {
                //noinspection ResultOfMethodCallIgnored
                target.delete();
                throw new IllegalStateException("Downloaded APK failed package verification");
            }
            if (cb != null) cb.onProgress(tag, target.length(), target.length(), 100);

            ret.put("ok", true);
            ret.put("path", target.getAbsolutePath());
            ret.put("bytes", target.length());
            return ret;
        } catch (Exception e) {
            if (part.exists()) {
                //noinspection ResultOfMethodCallIgnored
                part.delete();
            }
            ret.put("ok", false);
            ret.put("error", e.getMessage() != null ? e.getMessage() : "APK download failed");
            return ret;
        } finally {
            if (conn != null) conn.disconnect();
            downloading.set(false);
        }
    }

    static JSObject installApk(Context ctx, Activity act, String apkPath, String tag) {
        JSObject ret = new JSObject();
        if (!canRequestInstalls(ctx)) {
            ret.put("started", false);
            ret.put("needsPermission", true);
            ret.put("error", "Allow installing updates from Armory Fit first");
            return ret;
        }

        if (apkPath == null || apkPath.trim().isEmpty()) {
            ret.put("started", false);
            ret.put("error", "Missing APK path");
            return ret;
        }

        File apkFile = new File(apkPath);
        InstalledVersion installed = getInstalledVersion(ctx);
        if (!verifyApk(ctx, apkFile, installed.build + 1)) {
            ret.put("started", false);
            ret.put("error", "APK is missing, outdated, or invalid");
            return ret;
        }

        String normalizedTag = tag != null && !tag.trim().isEmpty() ? tag.trim() : "";
        if (normalizedTag.isEmpty()) {
            int[] parts = parseVersionParts(apkFile.getName());
            normalizedTag = parts != null ? ("v" + parts[0] + "." + parts[1]) : "";
        }

        ctx.getSharedPreferences(PREFS, Context.MODE_PRIVATE)
                .edit()
                .putString(PREF_UPDATE_TAG, normalizedTag)
                .putString(PREF_UPDATE_PREV_TAG, installed.tag())
                .putLong(PREF_UPDATE_STARTED_MS, System.currentTimeMillis())
                .apply();

        // Primary path: PackageInstaller.Session with USER_ACTION_NOT_REQUIRED + update ownership.
        try {
            PackageInstaller installer = ctx.getPackageManager().getPackageInstaller();
            PackageInstaller.SessionParams params = new PackageInstaller.SessionParams(
                    PackageInstaller.SessionParams.MODE_FULL_INSTALL);
            params.setAppPackageName(ctx.getPackageName());
            params.setSize(apkFile.length());
            if (Build.VERSION.SDK_INT >= 31) {
                params.setRequireUserAction(PackageInstaller.SessionParams.USER_ACTION_NOT_REQUIRED);
            }
            if (Build.VERSION.SDK_INT >= 33) {
                params.setPackageSource(PackageInstaller.PACKAGE_SOURCE_OTHER);
            }
            if (Build.VERSION.SDK_INT >= 34) {
                params.setRequestUpdateOwnership(true);
            }

            int sessionId = installer.createSession(params);
            try (PackageInstaller.Session session = installer.openSession(sessionId)) {
                try (InputStream in = new FileInputStream(apkFile);
                     OutputStream out = session.openWrite("armory-fit.apk", 0, apkFile.length())) {
                    byte[] buf = new byte[65536];
                    int n;
                    while ((n = in.read(buf)) >= 0) {
                        if (n > 0) out.write(buf, 0, n);
                    }
                    session.fsync(out);
                }

                Intent statusIntent = new Intent(ctx, AppUpdateReceiver.class)
                        .setAction(ACTION_INSTALL_STATUS)
                        .putExtra("tag", normalizedTag);
                int piFlags = PendingIntent.FLAG_UPDATE_CURRENT
                        | (Build.VERSION.SDK_INT >= 31 ? PendingIntent.FLAG_MUTABLE : 0);
                PendingIntent statusPi = PendingIntent.getBroadcast(ctx, sessionId, statusIntent, piFlags);
                session.commit(statusPi.getIntentSender());
            }

            ret.put("started", true);
            ret.put("mode", "session");
            return ret;
        } catch (Exception sessionErr) {
            // Fallback: FileProvider ACTION_VIEW installer intent.
            try {
                Uri contentUri = FileProvider.getUriForFile(ctx, ctx.getPackageName() + ".fileprovider", apkFile);
                Intent view = new Intent(Intent.ACTION_VIEW);
                view.setDataAndType(contentUri, "application/vnd.android.package-archive");
                view.addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION | Intent.FLAG_ACTIVITY_NEW_TASK);
                if (act != null) {
                    act.startActivity(view);
                } else {
                    ctx.startActivity(view);
                }
                ret.put("started", true);
                ret.put("mode", "view");
                return ret;
            } catch (Exception viewErr) {
                ret.put("started", false);
                ret.put("error", viewErr.getMessage() != null ? viewErr.getMessage() : sessionErr.getMessage());
                return ret;
            }
        }
    }

    static void openUnknownSourcesSettings(Context ctx) {
        if (Build.VERSION.SDK_INT >= 26) {
            Intent i = new Intent(
                    Settings.ACTION_MANAGE_UNKNOWN_APP_SOURCES,
                    Uri.parse("package:" + ctx.getPackageName()));
            i.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK);
            ctx.startActivity(i);
        }
    }

    static void postUpdatedNotif(Context ctx, String tag) {
        postUpdatedNotif(ctx, tag, "");
    }

    static void postUpdatedNotif(Context ctx, String tag, String fromTag) {
        try {
            NotificationManager nm = ctx.getSystemService(NotificationManager.class);
            if (nm == null) return;
            if (Build.VERSION.SDK_INT >= 26) {
                NotificationChannel ch = new NotificationChannel(
                        NOTIF_CHANNEL,
                        "App updates",
                        NotificationManager.IMPORTANCE_DEFAULT);
                ch.setDescription("Shown when Armory Fit finishes installing an automatic update");
                nm.createNotificationChannel(ch);
            }
            String cleanTag = tag != null ? tag.trim() : "";
            String cleanFrom = fromTag != null ? fromTag.trim() : "";
            Intent launch = new Intent(ctx, MainActivity.class)
                    .setAction(ACTION_OPEN_WHATS_NEW)
                    .putExtra(EXTRA_WHATS_NEW_TAG, cleanTag)
                    .putExtra(EXTRA_WHATS_NEW_FROM_TAG, cleanFrom)
                    .setFlags(Intent.FLAG_ACTIVITY_NEW_TASK | Intent.FLAG_ACTIVITY_CLEAR_TOP | Intent.FLAG_ACTIVITY_SINGLE_TOP);
            PendingIntent pi = PendingIntent.getActivity(
                    ctx,
                    NOTIF_ID,
                    launch,
                    PendingIntent.FLAG_UPDATE_CURRENT | PendingIntent.FLAG_IMMUTABLE);
            String title = !cleanTag.isEmpty()
                    ? ("Armory Fit updated to " + cleanTag)
                    : "Armory Fit updated";
            NotificationCompat.Builder b = new NotificationCompat.Builder(ctx, NOTIF_CHANNEL)
                    .setSmallIcon(R.drawable.ic_stat_armory)
                    .setContentTitle(title)
                    .setContentText("Tap to see what's new")
                    .setAutoCancel(true)
                    .setContentIntent(pi)
                    .addAction(0, "What's New", pi)
                    .setPriority(NotificationCompat.PRIORITY_DEFAULT);
            nm.notify(NOTIF_ID, b.build());
        } catch (Exception ignored) {
        }
    }

    static void handleWhatsNewIntent(Context ctx, Intent intent) {
        if (ctx == null || intent == null) return;
        if (!ACTION_OPEN_WHATS_NEW.equals(intent.getAction())) return;
        String tag = intent.getStringExtra(EXTRA_WHATS_NEW_TAG);
        String fromTag = intent.getStringExtra(EXTRA_WHATS_NEW_FROM_TAG);
        if (tag == null || tag.trim().isEmpty()) {
            tag = getInstalledVersion(ctx).tag();
        } else {
            tag = tag.trim();
        }
        fromTag = fromTag != null ? fromTag.trim() : "";
        cancelUpdateNotif(ctx);

        // Clear the post-update toast markers so tapping the notification opens the sheet directly without a duplicate toast.
        SharedPreferences prefs = ctx.getSharedPreferences(PREFS, Context.MODE_PRIVATE);
        boolean deliveredLive = WorkoutServicePlugin.emitOpenWhatsNew(tag, fromTag);
        SharedPreferences.Editor ed = prefs.edit()
                .remove(PREF_JUST_INSTALLED_TAG)
                .remove(PREF_JUST_INSTALLED_FROM_TAG);
        if (!deliveredLive) {
            ed.putString(PREF_PENDING_WHATS_NEW_TAG, tag);
            if (!fromTag.isEmpty()) ed.putString(PREF_PENDING_WHATS_NEW_FROM_TAG, fromTag);
            else ed.remove(PREF_PENDING_WHATS_NEW_FROM_TAG);
        }
        ed.apply();
    }

    static JSObject consumePendingWhatsNew(Context ctx) {
        JSObject out = new JSObject();
        SharedPreferences prefs = ctx.getSharedPreferences(PREFS, Context.MODE_PRIVATE);
        String tag = prefs.getString(PREF_PENDING_WHATS_NEW_TAG, "");
        String fromTag = prefs.getString(PREF_PENDING_WHATS_NEW_FROM_TAG, "");
        if (tag != null && !tag.isEmpty()) {
            prefs.edit()
                    .remove(PREF_PENDING_WHATS_NEW_TAG)
                    .remove(PREF_PENDING_WHATS_NEW_FROM_TAG)
                    .apply();
            out.put("open", true);
            out.put("tag", tag);
            if (fromTag != null && !fromTag.isEmpty()) out.put("fromTag", fromTag);
        } else {
            out.put("open", false);
        }
        return out;
    }

    static void cancelUpdateNotif(Context ctx) {
        try {
            NotificationManager nm = ctx.getSystemService(NotificationManager.class);
            if (nm != null) nm.cancel(NOTIF_ID);
        } catch (Exception ignored) {
        }
    }

    private static String readUtf8(InputStream in) throws Exception {
        ByteArrayOutputStream baos = new ByteArrayOutputStream();
        byte[] buf = new byte[8192];
        int n;
        while ((n = in.read(buf)) >= 0) {
            if (n > 0) baos.write(buf, 0, n);
        }
        return new String(baos.toByteArray(), StandardCharsets.UTF_8);
    }
}
