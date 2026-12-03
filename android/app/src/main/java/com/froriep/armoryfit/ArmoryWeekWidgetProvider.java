package com.froriep.armoryfit;

import android.app.AlarmManager;
import android.app.PendingIntent;
import android.appwidget.AppWidgetManager;
import android.appwidget.AppWidgetProvider;
import android.content.ComponentName;
import android.content.Context;
import android.content.Intent;
import android.content.SharedPreferences;
import android.graphics.Color;
import android.net.Uri;
import android.os.Build;
import android.util.Log;
import android.view.View;
import android.widget.RemoteViews;

import org.json.JSONArray;
import org.json.JSONObject;

import java.text.SimpleDateFormat;
import java.util.Calendar;
import java.util.Date;
import java.util.Locale;

/**
 * Full-page Sun–Sat 1-week Armory Fit home screen widget with ‹ / › week carets,
 * Today reset, automatic midnight rollover, and tap-to-open Day Zoom deep links.
 */
public class ArmoryWeekWidgetProvider extends AppWidgetProvider {
    private static final String PREFS = "armory_widget_prefs";
    private static final String KEY_PAYLOAD = "calendar_payload_v1";
    private static final String KEY_OFFSET_PREFIX = "week_offset_";

    private static final String ACTION_PREV_WEEK = "com.froriep.armoryfit.WIDGET_PREV_WEEK";
    private static final String ACTION_NEXT_WEEK = "com.froriep.armoryfit.WIDGET_NEXT_WEEK";
    private static final String ACTION_TODAY_WEEK = "com.froriep.armoryfit.WIDGET_TODAY_WEEK";
    private static final String ACTION_MIDNIGHT_TICK = "com.froriep.armoryfit.WIDGET_MIDNIGHT_TICK";

    private static final int[] ROW_IDS = {
        R.id.day_row_0, R.id.day_row_1, R.id.day_row_2, R.id.day_row_3,
        R.id.day_row_4, R.id.day_row_5, R.id.day_row_6
    };
    private static final int[] DOW_IDS = {
        R.id.day_dow_0, R.id.day_dow_1, R.id.day_dow_2, R.id.day_dow_3,
        R.id.day_dow_4, R.id.day_dow_5, R.id.day_dow_6
    };
    private static final int[] NUM_IDS = {
        R.id.day_num_0, R.id.day_num_1, R.id.day_num_2, R.id.day_num_3,
        R.id.day_num_4, R.id.day_num_5, R.id.day_num_6
    };
    private static final int[] BAR_IDS = {
        R.id.day_bar_0, R.id.day_bar_1, R.id.day_bar_2, R.id.day_bar_3,
        R.id.day_bar_4, R.id.day_bar_5, R.id.day_bar_6
    };
    private static final int[] TITLE_IDS = {
        R.id.day_title_0, R.id.day_title_1, R.id.day_title_2, R.id.day_title_3,
        R.id.day_title_4, R.id.day_title_5, R.id.day_title_6
    };
    private static final int[] SUB_IDS = {
        R.id.day_sub_0, R.id.day_sub_1, R.id.day_sub_2, R.id.day_sub_3,
        R.id.day_sub_4, R.id.day_sub_5, R.id.day_sub_6
    };
    private static final int[] BADGE_IDS = {
        R.id.day_badge_0, R.id.day_badge_1, R.id.day_badge_2, R.id.day_badge_3,
        R.id.day_badge_4, R.id.day_badge_5, R.id.day_badge_6
    };

    public static void savePayloadAndRefresh(Context ctx, String payloadJson) {
        if (ctx == null || payloadJson == null || payloadJson.isEmpty()) return;
        SharedPreferences prefs = ctx.getSharedPreferences(PREFS, Context.MODE_PRIVATE);
        prefs.edit().putString(KEY_PAYLOAD, payloadJson).apply();
        refreshAll(ctx);
        scheduleMidnightTick(ctx);
    }

    public static void refreshAll(Context ctx) {
        AppWidgetManager mgr = AppWidgetManager.getInstance(ctx);
        if (mgr == null) return;
        int[] ids = mgr.getAppWidgetIds(new ComponentName(ctx, ArmoryWeekWidgetProvider.class));
        for (int id : ids) {
            renderWidget(ctx, mgr, id);
        }
    }

    @Override
    public void onEnabled(Context context) {
        super.onEnabled(context);
        scheduleMidnightTick(context);
    }

    @Override
    public void onUpdate(Context context, AppWidgetManager appWidgetManager, int[] appWidgetIds) {
        for (int appWidgetId : appWidgetIds) {
            renderWidget(context, appWidgetManager, appWidgetId);
        }
        scheduleMidnightTick(context);
    }

    @Override
    public void onDeleted(Context context, int[] appWidgetIds) {
        SharedPreferences.Editor ed = context.getSharedPreferences(PREFS, Context.MODE_PRIVATE).edit();
        for (int id : appWidgetIds) {
            ed.remove(KEY_OFFSET_PREFIX + id);
        }
        ed.apply();
    }

    @Override
    public void onReceive(Context context, Intent intent) {
        super.onReceive(context, intent);
        if (intent == null || intent.getAction() == null) return;
        String action = intent.getAction();
        AppWidgetManager mgr = AppWidgetManager.getInstance(context);
        if (ACTION_PREV_WEEK.equals(action) || ACTION_NEXT_WEEK.equals(action) || ACTION_TODAY_WEEK.equals(action)) {
            int appWidgetId = intent.getIntExtra(AppWidgetManager.EXTRA_APPWIDGET_ID, AppWidgetManager.INVALID_APPWIDGET_ID);
            if (appWidgetId == AppWidgetManager.INVALID_APPWIDGET_ID) return;
            SharedPreferences prefs = context.getSharedPreferences(PREFS, Context.MODE_PRIVATE);
            int curOffset = prefs.getInt(KEY_OFFSET_PREFIX + appWidgetId, 0);
            int nextOffset = ACTION_TODAY_WEEK.equals(action) ? 0
                    : ACTION_PREV_WEEK.equals(action) ? curOffset - 1 : curOffset + 1;
            prefs.edit().putInt(KEY_OFFSET_PREFIX + appWidgetId, nextOffset).apply();
            if (mgr != null) renderWidget(context, mgr, appWidgetId);
            return;
        }
        if (ACTION_MIDNIGHT_TICK.equals(action)
                || Intent.ACTION_DATE_CHANGED.equals(action)
                || Intent.ACTION_TIMEZONE_CHANGED.equals(action)
                || Intent.ACTION_TIME_CHANGED.equals(action)) {
            refreshAll(context);
            scheduleMidnightTick(context);
        }
    }

    private static void scheduleMidnightTick(Context ctx) {
        try {
            AlarmManager am = (AlarmManager) ctx.getSystemService(Context.ALARM_SERVICE);
            if (am == null) return;
            Calendar cal = Calendar.getInstance();
            cal.add(Calendar.DAY_OF_YEAR, 1);
            cal.set(Calendar.HOUR_OF_DAY, 0);
            cal.set(Calendar.MINUTE, 0);
            cal.set(Calendar.SECOND, 5);
            cal.set(Calendar.MILLISECOND, 0);
            Intent i = new Intent(ctx, ArmoryWeekWidgetProvider.class).setAction(ACTION_MIDNIGHT_TICK);
            PendingIntent pi = PendingIntent.getBroadcast(
                    ctx, 9001, i, PendingIntent.FLAG_UPDATE_CURRENT | PendingIntent.FLAG_IMMUTABLE);
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.M) {
                am.setAndAllowWhileIdle(AlarmManager.RTC, cal.getTimeInMillis(), pi);
            } else {
                am.set(AlarmManager.RTC, cal.getTimeInMillis(), pi);
            }
        } catch (Exception ignored) {
        }
    }

    private static PendingIntent actionPendingIntent(Context ctx, String action, int appWidgetId, int slotCode) {
        Intent i = new Intent(ctx, ArmoryWeekWidgetProvider.class)
                .setAction(action)
                .putExtra(AppWidgetManager.EXTRA_APPWIDGET_ID, appWidgetId);
        return PendingIntent.getBroadcast(
                ctx, appWidgetId * 20 + slotCode, i, PendingIntent.FLAG_UPDATE_CURRENT | PendingIntent.FLAG_IMMUTABLE);
    }

    private static PendingIntent openDeepLinkIntent(Context ctx, String uriString, int requestCode) {
        Intent i = new Intent(Intent.ACTION_VIEW, Uri.parse(uriString), ctx, MainActivity.class)
                .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK | Intent.FLAG_ACTIVITY_CLEAR_TOP | Intent.FLAG_ACTIVITY_SINGLE_TOP);
        return PendingIntent.getActivity(
                ctx, requestCode, i, PendingIntent.FLAG_UPDATE_CURRENT | PendingIntent.FLAG_IMMUTABLE);
    }

    private static int colorForModality(String mod) {
        if ("airbike".equals(mod)) return Color.parseColor("#FF4D2E");
        if ("spin".equals(mod)) return Color.parseColor("#22C55E");
        if ("treadmill".equals(mod)) return Color.parseColor("#F59E0B");
        if ("ruck".equals(mod)) return Color.parseColor("#A78BFA");
        return Color.parseColor("#1E9BFF");
    }

    private static void renderWidget(Context ctx, AppWidgetManager mgr, int appWidgetId) {
        RemoteViews rv = new RemoteViews(ctx.getPackageName(), R.layout.widget_armory_week);
        rv.setOnClickPendingIntent(R.id.widget_header_brand, openDeepLinkIntent(ctx, "armory://open", appWidgetId * 20 + 11));
        rv.setOnClickPendingIntent(R.id.widget_footer_review, openDeepLinkIntent(ctx, "armory://open?route=review", appWidgetId * 20 + 12));
        rv.setOnClickPendingIntent(R.id.widget_empty, openDeepLinkIntent(ctx, "armory://open", appWidgetId * 20 + 13));

        SharedPreferences prefs = ctx.getSharedPreferences(PREFS, Context.MODE_PRIVATE);
        String raw = prefs.getString(KEY_PAYLOAD, null);
        if (raw == null || raw.isEmpty()) {
            rv.setViewVisibility(R.id.widget_empty, View.VISIBLE);
            rv.setViewVisibility(R.id.widget_rows, View.GONE);
            rv.setTextViewText(R.id.widget_span, "SYNC NEEDED");
            rv.setTextViewText(R.id.widget_wk_label, "");
            rv.setViewVisibility(R.id.widget_wk_label, View.GONE);
            rv.setViewVisibility(R.id.widget_btn_today, View.GONE);
            rv.setViewVisibility(R.id.widget_btn_prev, View.GONE);
            rv.setViewVisibility(R.id.widget_btn_next, View.GONE);
            rv.setTextViewText(R.id.widget_footer_sync, "");
            mgr.updateAppWidget(appWidgetId, rv);
            return;
        }

        try {
            JSONObject root = new JSONObject(raw);
            JSONArray weeks = root.optJSONArray("weeks");
            if (weeks == null || weeks.length() == 0) {
                rv.setViewVisibility(R.id.widget_empty, View.VISIBLE);
                rv.setViewVisibility(R.id.widget_rows, View.GONE);
                rv.setTextViewText(R.id.widget_span, "SYNC NEEDED");
                rv.setTextViewText(R.id.widget_wk_label, "");
                rv.setViewVisibility(R.id.widget_wk_label, View.GONE);
                rv.setViewVisibility(R.id.widget_btn_today, View.GONE);
                rv.setViewVisibility(R.id.widget_btn_prev, View.GONE);
                rv.setViewVisibility(R.id.widget_btn_next, View.GONE);
                rv.setTextViewText(R.id.widget_footer_sync, "");
                mgr.updateAppWidget(appWidgetId, rv);
                return;
            }

            String todayYmd = new SimpleDateFormat("yyyy-MM-dd", Locale.US).format(Calendar.getInstance().getTime());
            int currentWeekIdx = 0;
            for (int w = 0; w < weeks.length(); w++) {
                JSONObject wkObj = weeks.getJSONObject(w);
                JSONArray daysArr = wkObj.optJSONArray("days");
                if (daysArr == null) continue;
                boolean containsToday = false;
                for (int d = 0; d < daysArr.length(); d++) {
                    if (todayYmd.equals(daysArr.getJSONObject(d).optString("ymd"))) {
                        containsToday = true;
                        break;
                    }
                }
                if (containsToday) {
                    currentWeekIdx = w;
                    break;
                }
            }

            int rawOffset = prefs.getInt(KEY_OFFSET_PREFIX + appWidgetId, 0);
            int targetIdx = Math.max(0, Math.min(weeks.length() - 1, currentWeekIdx + rawOffset));
            int effectiveOffset = targetIdx - currentWeekIdx;
            if (effectiveOffset != rawOffset) {
                prefs.edit().putInt(KEY_OFFSET_PREFIX + appWidgetId, effectiveOffset).apply();
            }

            JSONObject week = weeks.getJSONObject(targetIdx);
            rv.setViewVisibility(R.id.widget_empty, View.GONE);
            rv.setViewVisibility(R.id.widget_rows, View.VISIBLE);
            rv.setTextViewText(R.id.widget_span, week.optString("span", ""));
            String wkLabel = week.optString("wkLabel", "");
            rv.setTextViewText(R.id.widget_wk_label, wkLabel);
            rv.setViewVisibility(R.id.widget_wk_label, wkLabel.isEmpty() ? View.GONE : View.VISIBLE);

            rv.setViewVisibility(R.id.widget_btn_today, effectiveOffset == 0 ? View.GONE : View.VISIBLE);
            rv.setViewVisibility(R.id.widget_btn_prev, View.VISIBLE);
            rv.setViewVisibility(R.id.widget_btn_next, View.VISIBLE);
            rv.setOnClickPendingIntent(R.id.widget_btn_today, actionPendingIntent(ctx, ACTION_TODAY_WEEK, appWidgetId, 3));
            rv.setOnClickPendingIntent(R.id.widget_btn_prev, actionPendingIntent(ctx, ACTION_PREV_WEEK, appWidgetId, 1));
            rv.setOnClickPendingIntent(R.id.widget_btn_next, actionPendingIntent(ctx, ACTION_NEXT_WEEK, appWidgetId, 2));
            rv.setTextColor(R.id.widget_btn_prev, targetIdx > 0 ? Color.parseColor("#E2E8F0") : Color.parseColor("#3D4654"));
            rv.setTextColor(R.id.widget_btn_next, targetIdx < weeks.length() - 1 ? Color.parseColor("#E2E8F0") : Color.parseColor("#3D4654"));

            long genMs = root.optLong("generatedMs", 0L);
            if (genMs > 0L) {
                String syncTxt = "Updated " + new SimpleDateFormat("h:mm a", Locale.US).format(new Date(genMs));
                rv.setTextViewText(R.id.widget_footer_sync, syncTxt);
            } else {
                rv.setTextViewText(R.id.widget_footer_sync, "");
            }

            JSONArray days = week.getJSONArray("days");
            for (int i = 0; i < 7; i++) {
                JSONObject day = days.optJSONObject(i);
                if (day == null) continue;
                String ymd = day.optString("ymd", "");
                String dow = day.optString("dow", "");
                String dayNum = day.optString("dayNum", "");
                boolean isToday = todayYmd.equals(ymd);
                boolean isPast = !todayYmd.isEmpty() && ymd.compareTo(todayYmd) < 0;

                rv.setTextViewText(DOW_IDS[i], dow);
                rv.setTextViewText(NUM_IDS[i], dayNum);
                rv.setTextColor(DOW_IDS[i], isToday ? Color.parseColor("#1E9BFF") : Color.parseColor("#8A94A3"));
                rv.setTextColor(NUM_IDS[i], isToday ? Color.parseColor("#FFFFFF") : Color.parseColor("#E2E8F0"));
                rv.setInt(ROW_IDS[i], "setBackgroundResource", isToday ? R.drawable.widget_row_today_bg : R.drawable.widget_row_bg);
                rv.setOnClickPendingIntent(ROW_IDS[i], openDeepLinkIntent(ctx, "armory://open?date=" + ymd, appWidgetId * 20 + 4 + i));

                JSONArray items = day.optJSONArray("items");
                if (items == null || items.length() == 0) {
                    rv.setInt(BAR_IDS[i], "setBackgroundColor", Color.parseColor("#2A333E"));
                    rv.setTextViewText(TITLE_IDS[i], "Rest Day");
                    rv.setTextColor(TITLE_IDS[i], Color.parseColor("#6E7887"));
                    rv.setViewVisibility(SUB_IDS[i], View.GONE);
                    if (isToday) {
                        rv.setViewVisibility(BADGE_IDS[i], View.VISIBLE);
                        rv.setTextViewText(BADGE_IDS[i], "TODAY");
                        rv.setTextColor(BADGE_IDS[i], Color.parseColor("#93C5FD"));
                        rv.setInt(BADGE_IDS[i], "setBackgroundResource", R.drawable.widget_badge_today);
                    } else {
                        rv.setViewVisibility(BADGE_IDS[i], View.GONE);
                    }
                    continue;
                }

                JSONObject first = items.getJSONObject(0);
                String mod = first.optString("modality", "strength");
                rv.setInt(BAR_IDS[i], "setBackgroundColor", colorForModality(mod));

                StringBuilder titleSb = new StringBuilder(first.optString("title", ""));
                for (int k = 1; k < items.length(); k++) {
                    titleSb.append(" + ").append(items.getJSONObject(k).optString("title", ""));
                }
                rv.setTextViewText(TITLE_IDS[i], titleSb.toString());

                int doneCount = 0;
                boolean allSkipped = true;
                boolean anyMoved = false;
                for (int k = 0; k < items.length(); k++) {
                    String st = items.getJSONObject(k).optString("state", "pending");
                    if ("done".equals(st)) doneCount++;
                    if (!"skipped".equals(st)) allSkipped = false;
                    if ("moved".equals(st)) anyMoved = true;
                }
                boolean allDone = doneCount == items.length();

                rv.setTextColor(TITLE_IDS[i], allSkipped ? Color.parseColor("#94A3B8") : Color.parseColor("#FFFFFF"));

                String sub;
                if (items.length() == 1) {
                    sub = first.optString("sub", "");
                } else {
                    StringBuilder subSb = new StringBuilder();
                    for (int k = 0; k < items.length(); k++) {
                        String sPart = items.getJSONObject(k).optString("sub", "").trim();
                        if (sPart.isEmpty()) continue;
                        if (subSb.length() > 0) subSb.append(" · ");
                        subSb.append(sPart);
                    }
                    sub = subSb.toString();
                }
                if (sub.isEmpty()) {
                    rv.setViewVisibility(SUB_IDS[i], View.GONE);
                } else {
                    rv.setViewVisibility(SUB_IDS[i], View.VISIBLE);
                    rv.setTextViewText(SUB_IDS[i], sub);
                }

                if (allDone) {
                    rv.setViewVisibility(BADGE_IDS[i], View.VISIBLE);
                    rv.setTextViewText(BADGE_IDS[i], "✓");
                    rv.setTextColor(BADGE_IDS[i], Color.parseColor("#86EFAC"));
                    rv.setInt(BADGE_IDS[i], "setBackgroundResource", R.drawable.widget_badge_done);
                } else if (allSkipped) {
                    rv.setViewVisibility(BADGE_IDS[i], View.VISIBLE);
                    rv.setTextViewText(BADGE_IDS[i], "SKIP");
                    rv.setTextColor(BADGE_IDS[i], Color.parseColor("#FCD34D"));
                    rv.setInt(BADGE_IDS[i], "setBackgroundResource", R.drawable.widget_badge_skip);
                } else if (isToday) {
                    rv.setViewVisibility(BADGE_IDS[i], View.VISIBLE);
                    rv.setTextViewText(BADGE_IDS[i], "TODAY");
                    rv.setTextColor(BADGE_IDS[i], Color.parseColor("#93C5FD"));
                    rv.setInt(BADGE_IDS[i], "setBackgroundResource", R.drawable.widget_badge_today);
                } else if (anyMoved) {
                    rv.setViewVisibility(BADGE_IDS[i], View.VISIBLE);
                    rv.setTextViewText(BADGE_IDS[i], "MOVED");
                    rv.setTextColor(BADGE_IDS[i], Color.parseColor("#BAE6FD"));
                    rv.setInt(BADGE_IDS[i], "setBackgroundResource", R.drawable.widget_badge_moved);
                } else if (doneCount > 0) {
                    rv.setViewVisibility(BADGE_IDS[i], View.VISIBLE);
                    rv.setTextViewText(BADGE_IDS[i], doneCount + "/" + items.length());
                    rv.setTextColor(BADGE_IDS[i], Color.parseColor("#86EFAC"));
                    rv.setInt(BADGE_IDS[i], "setBackgroundResource", R.drawable.widget_badge_done);
                } else {
                    rv.setViewVisibility(BADGE_IDS[i], View.GONE);
                }
            }
        } catch (Exception e) {
            Log.e("ArmoryWidget", "renderWidget failed", e);
            rv.setViewVisibility(R.id.widget_empty, View.VISIBLE);
            rv.setViewVisibility(R.id.widget_rows, View.GONE);
            rv.setViewVisibility(R.id.widget_btn_today, View.GONE);
            rv.setViewVisibility(R.id.widget_btn_prev, View.GONE);
            rv.setViewVisibility(R.id.widget_btn_next, View.GONE);
        }

        mgr.updateAppWidget(appWidgetId, rv);
    }
}
