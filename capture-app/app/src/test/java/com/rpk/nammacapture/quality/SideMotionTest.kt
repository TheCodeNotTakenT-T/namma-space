package com.rpk.nammacapture.quality

import com.rpk.nammacapture.analysis.FrameAnalyzer
import com.rpk.nammacapture.analysis.LumaFrame
import kotlin.math.*
import kotlin.random.Random
import org.junit.Assert.*
import org.junit.Test

class SideMotionTest {
    // Track actual pixels at 10 Hz. Two textured strips simulate near and far surfaces.
    // For yaw rotate the camera ray, including its vertical perspective change.
    private fun sequence(kind: String): Pair<Double, Double> {
        val rng = Random(38)
        val texture = ByteArray(320 * 200) { rng.nextInt(60, 220).toByte() }
        val analyzer = FrameAnalyzer()
        val side = SideMotion()
        val walk = SideMotion(horizontalOnly = false)
        for (n in 0..42) {
            val a = n * .006
            val c = cos(a)
            val s = sin(a)
            val image = ByteArray(320*180) { i ->
                val u = i % 320 - 160
                val v = i / 320 - 90
                val x = when(kind) {
                    "yaw" -> ((u*c + 228*s)/(c - u*s/228)).roundToInt()
                    "pan" -> u + n*2
                    "across" -> u + if (v < 0) n else n*3
                    else -> u
                }
                val y = when(kind) {
                    "yaw" -> (v/(c - u*s/228)).roundToInt()
                    "vertical" -> v + if (u < 0) n else n*3
                    else -> v
                }
                texture[(x+480)/3 + (y+300)/3*320]
            }
            val m = analyzer.analyze(LumaFrame(320, 180, image, (n+1)*100_000_000L))
            side.add(n / 10.0, m)
            walk.add(n / 10.0, m)
        }
        return side.seenAt to walk.seenAt
    }

    @Test fun noSensors() {
        for (kind in listOf("still", "pan", "yaw")) assertEquals(kind, -1.0 to -1.0, sequence(kind))
        val across = sequence("across")
        assertTrue(across.toString(), across.first in 1.5..4.2 && across.second > 0)
        assertEquals(-1.0, sequence("vertical").first, 0.0)
    }
}
