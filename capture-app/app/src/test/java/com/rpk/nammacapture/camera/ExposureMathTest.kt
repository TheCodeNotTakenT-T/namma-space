package com.rpk.nammacapture.camera

import com.rpk.nammacapture.settings.ExposurePlan
import com.rpk.nammacapture.settings.LightMode
import com.rpk.nammacapture.settings.ManualShutter
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

/** The Light setting's shutter and ISO choices, on a sensor with 1/8000..1/4 s and ISO 100..6400. */
class ExposureMathTest {
    private val ms = 1_000_000L

    private fun pick(meteredNs: Long, iso: Int, flicker: Int, plan: ExposurePlan, expMax: Long = 250 * ms) =
        ExposureMath.choose(meteredNs, iso, flicker, plan, 10 * ms, 4 * ms, 125_000L, expMax, 100, 6400)

    private fun near(expected: Long, actual: Long) = assertEquals(expected.toDouble(), actual.toDouble(), 2e4)

    @Test
    fun normalUnderFiftyHertzIsOnePeriodAndCapsIsoAt3200() {
        val x = pick(33 * ms, 3200, 50, ExposurePlan(LightMode.NORMAL))       // a dim room: auto exposure went to 1/30 s
        near(10 * ms, x.exposureNs)
        assertEquals(3200, x.iso)
        assertTrue(x.underexposed)
    }

    @Test
    fun dimRoomTakesASecondPeriodOnlyWhenNeeded() {
        val dark = pick(33 * ms, 3200, 50, ExposurePlan(LightMode.DIM))
        near(20 * ms, dark.exposureNs)                                       // 1/50 s: twice the light of Normal
        assertEquals(3200, dark.iso)
        val bright = pick(10 * ms, 400, 50, ExposurePlan(LightMode.DIM))
        near(10 * ms, bright.exposureNs)                                     // enough light: stays at 1/100 s
        assertEquals(400, bright.iso)
        assertFalse(bright.underexposed)
    }

    @Test
    fun veryDimAllowsIso6400() {
        val x = pick(66 * ms, 3200, 50, ExposurePlan(LightMode.VERY_DIM))
        near(20 * ms, x.exposureNs)
        assertEquals(6400, x.iso)
    }

    @Test
    fun sixtyHertzUsesItsOwnPeriods() {
        near(8_333_333L, pick(33 * ms, 3200, 60, ExposurePlan(LightMode.NORMAL)).exposureNs)
        near(16_666_667L, pick(66 * ms, 3200, 60, ExposurePlan(LightMode.DIM)).exposureNs)
    }

    @Test
    fun steadyDaylightPrefersAFastShutter() {
        val x = pick(1 * ms, 200, 0, ExposurePlan(LightMode.NORMAL))         // light 2e8: 1/250 s at ISO 50 is too low
        near(2 * ms, x.exposureNs)
        assertEquals(100, x.iso)
        val y = pick(10 * ms, 400, 0, ExposurePlan(LightMode.NORMAL))
        near(4 * ms, y.exposureNs)
        assertEquals(1000, y.iso)
    }

    @Test
    fun aSensorThatCannotReachTwoPeriodsNeverGetsAnInBetweenShutter() {
        val x = pick(33 * ms, 3200, 50, ExposurePlan(LightMode.DIM), expMax = 15 * ms)
        near(10 * ms, x.exposureNs)                                          // not 15 ms, which would band
    }

    @Test
    fun manualIsTakenAsGivenAndFlagsBrightnessMismatch() {
        val dim = pick(10 * ms, 1600, 50, ExposurePlan(LightMode.MANUAL, ManualShutter.TWO, 800))
        near(20 * ms, dim.exposureNs)
        assertEquals(800, dim.iso)
        assertFalse(dim.underexposed)
        assertFalse(dim.overexposed)
        val hot = pick(10 * ms, 200, 50, ExposurePlan(LightMode.MANUAL, ManualShutter.ONE, 3200))
        assertTrue(hot.overexposed)
        near(4 * ms, pick(10 * ms, 200, 50, ExposurePlan(LightMode.MANUAL, ManualShutter.DAYLIGHT, 400)).exposureNs)
    }

    @Test
    fun ceilingsMatchTheModes() {
        assertEquals(10.0 * ms * 3200, ExposureMath.ceiling(ExposurePlan(LightMode.NORMAL), 10 * ms, 4 * ms, 250 * ms, 100, 6400).first, 1.0)
        assertEquals(20.0 * ms * 3200, ExposureMath.ceiling(ExposurePlan(LightMode.DIM), 10 * ms, 4 * ms, 250 * ms, 100, 6400).first, 1.0)
        assertEquals(20.0 * ms * 6400, ExposureMath.ceiling(ExposurePlan(LightMode.VERY_DIM), 10 * ms, 4 * ms, 250 * ms, 100, 6400).first, 1.0)
        val manual = ExposureMath.ceiling(ExposurePlan(LightMode.MANUAL, ManualShutter.TWO, 800), 10 * ms, 4 * ms, 250 * ms, 100, 6400)
        assertEquals(20.0 * ms * 800, manual.first, 1.0)
        assertTrue(manual.second)
    }

    @Test
    fun mainsIsTheLocalDefaultUnlessTheCameraDetectsIt() {
        assertEquals(50, ExposureMath.inferMains(33_333_333L, 50))   // AE at the 1/30 s cap: 4 x 8.33 ms, still 50 Hz
        assertEquals(50, ExposureMath.inferMains(16_666_667L, 50))   // flicker-free lamps, AE at 1/60 s (R01): not 60 Hz
        assertEquals(50, ExposureMath.inferMains(20_000_000L, 50))
        assertEquals(0, ExposureMath.inferMains(5_000_000L, 50))     // bright steady light
    }

    @Test
    fun wholeFlickerPeriodsAreSafe() {
        assertTrue(ExposureMath.flickerSafe(10_000_000L, 50))
        assertTrue(ExposureMath.flickerSafe(20_000_000L, 50))
        assertFalse(ExposureMath.flickerSafe(8_333_333L, 50))
        assertTrue(ExposureMath.flickerSafe(8_333_333L, 60))
        assertTrue(ExposureMath.flickerSafe(4_000_000L, 0))
    }
}
