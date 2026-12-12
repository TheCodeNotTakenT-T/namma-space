package com.rpk.nammacapture.analysis

import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test
import java.util.Random
import kotlin.math.hypot

/** The hand-written measurements checked on synthetic frames with known answers. */
class FrameAnalyzerTest {
    private val w = 640
    private val h = 360

    /** A textured scene (blobs and edges) rendered with an offset, so two renders differ by an exact shift. */
    private fun scene(seed: Long, dx: Float = 0f, dy: Float = 0f, blur: Int = 0): ByteArray {
        val rnd = Random(seed)
        val blobs = Array(220) { floatArrayOf(rnd.nextFloat() * 760 - 60, rnd.nextFloat() * 480 - 60, 6 + rnd.nextFloat() * 22, rnd.nextFloat() * 200 + 30) }
        val img = FloatArray(w * h) { 90f }
        for (y in 0 until h) for (x in 0 until w) {
            val sx = x - dx
            val sy = y - dy
            var v = 90f
            for (b in blobs) if (kotlin.math.abs(sx - b[0]) < b[2] && kotlin.math.abs(sy - b[1]) < b[2] * 0.7f) v = b[3]
            img[y * w + x] = v
        }
        var out = img
        repeat(blur) { out = boxBlur(out) }
        return ByteArray(w * h) { out[it].toInt().coerceIn(0, 255).toByte() }
    }

    private fun boxBlur(src: FloatArray): FloatArray {
        val out = src.copyOf()
        for (y in 1 until h - 1) for (x in 1 until w - 1) {
            var s = 0f
            for (j in -1..1) for (i in -1..1) s += src[(y + j) * w + x + i]
            out[y * w + x] = s / 9f
        }
        return out
    }

    @Test
    fun flowMatchesAKnownShift() {
        val a = FrameAnalyzer()
        a.analyze(LumaFrame(w, h, scene(1), 0L))
        val m = a.analyze(LumaFrame(w, h, scene(1, dx = 8f, dy = 4f), 33_000_000L))
        // 8, 4 px at 640 wide is 4, 2 px at 320 wide: median motion 4.47 px = 0.01398 of the width
        val expected = hypot(4.0, 2.0) / FrameAnalyzer.SMALL_WIDTH
        assertTrue("flow ${m.flowFrac} vs $expected", !m.flowFrac.isNaN())
        assertEquals(expected, m.flowFrac, expected * 0.15)
        assertTrue("tracked ${m.trackedShare}", m.trackedShare > 0.7)
        assertEquals(0.033, m.dtSec, 1e-6)
    }

    @Test
    fun plainWallHasLittleDetail() {
        val rnd = Random(3)
        val wall = ByteArray(w * h) { (128 + rnd.nextGaussian() * 1.5).toInt().toByte() }   // flat paint plus sensor noise
        val m = FrameAnalyzer().analyze(LumaFrame(w, h, wall, 0L))
        assertTrue("corners on a plain wall: ${m.corners}", m.corners < 25)
        val textured = FrameAnalyzer().analyze(LumaFrame(w, h, scene(2), 0L))
        assertTrue("corners in a furnished view: ${textured.corners}", textured.corners >= 60)
    }

    @Test
    fun blurLowersSharpness() {
        val sharp = FrameAnalyzer().analyze(LumaFrame(w, h, scene(4), 0L)).sharpness
        val soft = FrameAnalyzer().analyze(LumaFrame(w, h, scene(4, blur = 3), 0L)).sharpness
        assertTrue("sharp $sharp soft $soft", soft < 0.6 * sharp)
    }

    @Test
    fun briefRecognisesTheSameViewOnly() {
        val start = FrameAnalyzer().analyze(LumaFrame(w, h, scene(5), 0L))
        val again = FrameAnalyzer().analyze(LumaFrame(w, h, scene(5, dx = 10f, dy = -6f), 0L))
        val elsewhere = FrameAnalyzer().analyze(LumaFrame(w, h, scene(6), 0L))
        val ref = Brief.describe(start.small, start.smallWidth, start.smallHeight, start.keypoints)
        val same = Brief.match(ref, Brief.describe(again.small, again.smallWidth, again.smallHeight, again.keypoints))
        val other = Brief.match(ref, Brief.describe(elsewhere.small, elsewhere.smallWidth, elsewhere.smallHeight, elsewhere.keypoints))
        assertTrue("same view $same", same >= 25)
        assertTrue("other view $other", other < 10)
    }

    @Test
    fun movingThingIsFoundOnlyWhereSomethingMoved() {
        val a = FrameAnalyzer()
        a.analyze(LumaFrame(w, h, scene(7), 0L))
        val still = a.analyze(LumaFrame(w, h, scene(7), 66_000_000L))
        assertEquals(0, still.movingBlocks)
        // a "person": a bright patch appears in one part of an otherwise unchanged view
        val moved = scene(7).also { img -> for (y in 120 until 260) for (x in 300 until 380) img[y * w + x] = 250.toByte() }
        val m = a.analyze(LumaFrame(w, h, moved, 132_000_000L))
        assertTrue("moving blocks ${m.movingBlocks} of ${m.blockCount}", m.movingBlocks >= 4 && m.movingBlocks < m.blockCount / 4)
    }

    @Test
    fun aPatternedViewDriftingByAFractionOfAPixelIsNotMoving() {
        // R01, 11 Dec: a patterned fabric with the phone nearly still read as "something moving" for 33% of the take.
        val a = FrameAnalyzer()
        a.analyze(LumaFrame(w, h, scene(11, blur = 1), 0L))
        var worst = 0
        for ((k, d) in listOf(0.4f, 0.9f, 1.4f, 1.9f).withIndex()) {
            val m = a.analyze(LumaFrame(w, h, scene(11, dx = d, dy = d * 0.5f, blur = 1), (k + 1) * 66_000_000L))
            worst = maxOf(worst, m.movingBlocks)
        }
        assertTrue("moving blocks $worst on a drifting, unchanged view", worst < 4)
    }
}
