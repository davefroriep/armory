package com.froriep.armoryfit;

import static org.junit.Assert.*;

import org.junit.Test;

public class CardioOverlayGaugeTest {

    @Test
    public void airbikeTarget_tracksOnLowHotAndStale() {
        CardioOverlay.GaugeState ok = CardioOverlay.computeGauge(
                55.0, -1, -1.0, false,
                false, -1.0, -1, -1.0, false,
                false, false, true,
                55.0, 228.0, 0.0);
        assertTrue(ok.visible);
        assertFalse(ok.ramp);
        assertTrue(ok.hasNeedle);
        assertEquals(50.0f, ok.needlePct, 0.01f);
        assertEquals(50.0f, ok.targetMarkPct, 0.01f);
        assertEquals(CardioOverlay.LEVEL_OK, ok.level);
        assertEquals("55 RPM", ok.liveText);

        CardioOverlay.GaugeState low = CardioOverlay.computeGauge(
                55.0, -1, -1.0, false,
                false, -1.0, -1, -1.0, false,
                false, false, true,
                52.0, 195.0, 0.0);
        assertEquals(CardioOverlay.LEVEL_WARN, low.level);
        assertEquals("52 RPM", low.liveText);
        assertTrue(low.needlePct < 50.0f);

        CardioOverlay.GaugeState hot = CardioOverlay.computeGauge(
                55.0, -1, -1.0, false,
                false, -1.0, -1, -1.0, false,
                false, false, true,
                60.0, 288.0, 0.0);
        assertEquals(CardioOverlay.LEVEL_BAD, hot.level);
        assertEquals("60 RPM", hot.liveText);
        assertTrue(hot.needlePct > 50.0f);

        CardioOverlay.GaugeState stale = CardioOverlay.computeGauge(
                55.0, -1, -1.0, false,
                false, -1.0, -1, -1.0, false,
                false, false, false,
                55.0, 228.0, 0.0);
        assertTrue(stale.visible);
        assertFalse(stale.hasNeedle);
        assertEquals("", stale.liveText);
        assertEquals(CardioOverlay.LEVEL_IDLE, stale.level);
    }

    @Test
    public void airbikeRampUp_switchesToDualTargetMode() {
        CardioOverlay.GaugeState ramp = CardioOverlay.computeGauge(
                40.0, -1, -1.0, false,
                true, 56.0, -1, -1.0, false,
                true, false, true,
                48.0, 155.0, 0.0);
        assertTrue(ramp.visible);
        assertTrue(ramp.ramp);
        assertTrue(ramp.hiZoneWidthPct > 0f);
        assertTrue(ramp.loMarkPct >= 0f);
        assertTrue(ramp.hiMarkPct > ramp.loMarkPct);
        assertEquals(-1f, ramp.targetMarkPct, 0.01f);
        assertEquals(CardioOverlay.LEVEL_OK, ramp.level);
        assertEquals("48 RPM", ramp.liveText);
    }

    @Test
    public void setRest_hidesOutsidePreWarnAndRampsInsidePreWarn() {
        CardioOverlay.GaugeState rest = CardioOverlay.computeGauge(
                -1.0, -1, -1.0, false,
                true, 56.0, -1, -1.0, false,
                false, false, true,
                20.0, 21.0, 0.0);
        assertFalse(rest.visible);

        CardioOverlay.GaugeState preWarnRest = CardioOverlay.computeGauge(
                -1.0, -1, -1.0, false,
                true, 56.0, -1, -1.0, false,
                true, false, true,
                38.0, 90.0, 0.0);
        assertTrue(preWarnRest.visible);
        assertTrue(preWarnRest.ramp);
        assertTrue(preWarnRest.hiZoneWidthPct > 0f);
    }

    @Test
    public void airbikeAllOut_extendsCorridorTo100AndFlagsFloor() {
        CardioOverlay.GaugeState onFloor = CardioOverlay.computeGauge(
                65.0, -1, -1.0, true,
                false, -1.0, -1, -1.0, false,
                false, false, true,
                66.0, 370.0, 0.0);
        assertTrue(onFloor.visible);
        assertEquals(100f, onFloor.zoneLeftPct + onFloor.zoneWidthPct, 0.01f);
        assertEquals(CardioOverlay.LEVEL_OK, onFloor.level);

        CardioOverlay.GaugeState under = CardioOverlay.computeGauge(
                65.0, -1, -1.0, true,
                false, -1.0, -1, -1.0, false,
                false, false, true,
                62.0, 315.0, 0.0);
        assertEquals(CardioOverlay.LEVEL_WARN, under.level);
    }

    @Test
    public void spinErg_tracksWattsAndLowCadenceWarn() {
        CardioOverlay.GaugeState ok = CardioOverlay.computeGauge(
                85.0, 220, -1.0, false,
                false, -1.0, -1, -1.0, false,
                false, false, true,
                85.0, 224.0, 0.0);
        assertTrue(ok.visible);
        assertEquals(CardioOverlay.LEVEL_OK, ok.level);
        assertEquals("224 W", ok.liveText);

        CardioOverlay.GaugeState hot = CardioOverlay.computeGauge(
                85.0, 220, -1.0, false,
                false, -1.0, -1, -1.0, false,
                false, false, true,
                85.0, 250.0, 0.0);
        assertEquals(CardioOverlay.LEVEL_BAD, hot.level);

        CardioOverlay.GaugeState slowCad = CardioOverlay.computeGauge(
                85.0, 220, -1.0, false,
                false, -1.0, -1, -1.0, false,
                false, false, true,
                55.0, 220.0, 0.0);
        assertEquals(CardioOverlay.LEVEL_WARN, slowCad.level);
    }

    @Test
    public void treadmill_tracksMphCorridor() {
        CardioOverlay.GaugeState ok = CardioOverlay.computeGauge(
                -1.0, -1, 5.5, false,
                false, -1.0, -1, -1.0, false,
                false, false, true,
                160.0, 0.0, 5.5);
        assertTrue(ok.visible);
        assertEquals(50.0f, ok.needlePct, 0.01f);
        assertEquals(CardioOverlay.LEVEL_OK, ok.level);
        assertEquals("5.5 mph", ok.liveText);

        CardioOverlay.GaugeState warn = CardioOverlay.computeGauge(
                -1.0, -1, 5.5, false,
                false, -1.0, -1, -1.0, false,
                false, false, true,
                150.0, 0.0, 5.1);
        assertEquals(CardioOverlay.LEVEL_WARN, warn.level);

        CardioOverlay.GaugeState bad = CardioOverlay.computeGauge(
                -1.0, -1, 5.5, false,
                false, -1.0, -1, -1.0, false,
                false, false, true,
                170.0, 0.0, 6.2);
        assertEquals(CardioOverlay.LEVEL_BAD, bad.level);
    }

    @Test
    public void completeWorkout_hidesGauge() {
        CardioOverlay.GaugeState done = CardioOverlay.computeGauge(
                55.0, -1, -1.0, false,
                false, -1.0, -1, -1.0, false,
                false, true, true,
                55.0, 228.0, 0.0);
        assertFalse(done.visible);
    }
}
