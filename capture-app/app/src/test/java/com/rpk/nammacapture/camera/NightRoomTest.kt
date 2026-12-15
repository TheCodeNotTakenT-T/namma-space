package com.rpk.nammacapture.camera

import com.rpk.nammacapture.analysis.FrameAnalyzer
import com.rpk.nammacapture.analysis.LumaFrame
import com.rpk.nammacapture.sensors.MotionSnapshot
import com.rpk.nammacapture.settings.ExposurePlan
import com.rpk.nammacapture.settings.Rules
import org.junit.Assert.*
import org.junit.Test
import kotlin.math.pow
import kotlin.math.roundToInt

/** Re-expose known 320 x 180 luma planes, including the lamp's unrecordable peak.
 * Neither the analyser nor the chooser gets access to the unclipped intensities. */
class NightRoomTest {
    private val ns = 10_000_000L
    private data class View(val iso: Int, val background: Int, val peak: Int, val rows: Int) {
        fun pixels(at: Int) = ByteArray(320 * 180) { i ->
            val scene = if (i / 320 < rows) peak else background
            (scene * (at.toDouble() / iso).pow(1 / 2.2)).roundToInt().coerceAtMost(255).toByte()
        }
    }

    private fun check(window: View, wardrobe: View = View(3200, 64, 64, 0)): Int {
        val survey = LightSurvey()
        survey.start(ExposurePlan().mode, true, 0L)
        val views = List(9) { View(1600, 90, 160, 4) } +
            listOf(View(1920, 85, 470, 4), wardrobe, window)
        views.forEachIndexed { k, view ->
            val m = FrameAnalyzer().analyze(LumaFrame(320, 180, view.pixels(view.iso), 0L))
            repeat(12) { step ->
                val motion = MotionSnapshot(orientationKnown = true, yawRaw = k * 30f + step * 2.5f)
                survey.sample((12 * k + step) * 100L, motion, m, ns, view.iso)
            }
            assertEquals(k + 1, survey.state.count)
            if (k < views.lastIndex) assertFalse(survey.confirm())
        }
        assertTrue(survey.confirm())
        val exposure = ExposureMath.choose(ns, 1600, 50, ExposurePlan(), ns, 4_000_000L,
            125_000L, 250_000_000L, 100, 6400, light = survey.exposure(ns * 1600.0)!!.light)
        val white = views.maxOf { v -> v.pixels(exposure.iso).count { (it.toInt() and 255) >= 250 } / 57600.0 }
        val dark = wardrobe.pixels(exposure.iso).first().toInt() and 255
        println("ISO ${exposure.iso}, darkest $dark, maximum white $white")
        assertEquals(ns, exposure.exposureNs)
        assertTrue(white <= Rules.WHITE_BUDGET)
        assertTrue(exposure.iso <= 3200)
        return exposure.iso
    }

    @Test fun lampLeavesRoomToLiftWardrobeWhileProtectingTheWindow() {
        val iso = check(View(2000, 80, 210, 20))
        // Old 1.5% limit treated the lamp as a window, capping ISO near 1182.
        val old = (1920 * 2.0.pow(-Rules.CLIPPED_STOPS)).roundToInt()
        assertTrue(64 * (old / 3200.0).pow(1 / 2.2) < 42)
        assertTrue(64 * (iso / 3200.0).pow(1 / 2.2) >= Rules.DARK_LUMA)
    }

    @Test fun widerBrighterWindowLimitsTheLift() {
        assertTrue(check(View(1600, 80, 240, 30)) in 1600..1750)
    }

    @Test fun broadWindowAlreadyClippedInPreviewKeepsTheSafetyMargin() {
        assertTrue(check(View(2000, 80, 280, 30)) in 1180..1240)
    }

    @Test fun normalUsesItsCeilingWhenThereIsRoom() {
        assertEquals(3200, check(View(2400, 85, 185, 20), View(3200, 53, 53, 0)))
    }
}
