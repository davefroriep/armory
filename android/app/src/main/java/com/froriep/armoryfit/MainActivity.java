package com.froriep.armoryfit;

import android.Manifest;
import android.content.Intent;
import android.content.SharedPreferences;
import android.content.pm.PackageManager;
import android.os.Build;
import android.os.Bundle;
import android.webkit.WebView;

import com.getcapacitor.BridgeActivity;

public class MainActivity extends BridgeActivity {
    @Override
    public void onCreate(Bundle savedInstanceState) {
        registerPlugin(WorkoutServicePlugin.class);
        super.onCreate(savedInstanceState);
        AppUpdater.handleWhatsNewIntent(this, getIntent());
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O && getBridge() != null && getBridge().getWebView() != null) {
            getBridge().getWebView().setRendererPriorityPolicy(WebView.RENDERER_PRIORITY_IMPORTANT, false);
        }
        SharedPreferences prefs = getSharedPreferences("armory_prefs", MODE_PRIVATE);
        if (Build.VERSION.SDK_INT >= 33
                && checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS) != PackageManager.PERMISSION_GRANTED
                && !prefs.getBoolean("notif_prompted", false)) {
            prefs.edit().putBoolean("notif_prompted", true).apply();
            requestPermissions(new String[] {Manifest.permission.POST_NOTIFICATIONS}, 1001);
        }
    }

    @Override
    protected void onNewIntent(Intent intent) {
        super.onNewIntent(intent);
        setIntent(intent);
        AppUpdater.handleWhatsNewIntent(this, intent);
    }

    @Override
    public void onStart() {
        super.onStart();
        AppUpdater.cancelUpdateNotif(this);
        WorkoutServicePlugin.setAppVisible(this, true);
        WorkoutServicePlugin.reapplyKeepScreenOn(this);
    }

    @Override
    public void onResume() {
        super.onResume();
        WorkoutServicePlugin.reapplyKeepScreenOn(this);
    }

    @Override
    public void onWindowFocusChanged(boolean hasFocus) {
        super.onWindowFocusChanged(hasFocus);
        if (hasFocus) {
            WorkoutServicePlugin.reapplyKeepScreenOn(this);
        }
    }

    @Override
    public void onPause() {
        super.onPause();
        if (ArmoryWebView.shouldStayAwakeInBackground() && getBridge() != null) {
            ArmoryWebView.wakeIfNeeded(getBridge().getWebView());
        }
    }

    @Override
    public void onStop() {
        WorkoutServicePlugin.setAppVisible(this, false);
        super.onStop();
        if (ArmoryWebView.shouldStayAwakeInBackground() && getBridge() != null) {
            ArmoryWebView.wakeIfNeeded(getBridge().getWebView());
        }
    }
}
