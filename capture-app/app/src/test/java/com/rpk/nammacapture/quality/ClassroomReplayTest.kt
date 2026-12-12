package com.rpk.nammacapture.quality

import com.rpk.nammacapture.analysis.FrameAnalyzer
import com.rpk.nammacapture.analysis.Brief
import com.rpk.nammacapture.analysis.LumaFrame
import com.rpk.nammacapture.sensors.MotionSnapshot
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Assume.assumeTrue
import org.junit.Test
import java.io.File

/** Optional real pixels. Prepare from tests/sample/classroom_30s.mp4 with tools/classroom_frames.py. */
class ClassroomReplayTest {
    private val clip = File("../build/replay/classroom.y")
    private val size = 480 * 270
    private val covered = ByteArray(size)
    private val frames by lazy {
        clip.inputStream().buffered().use { input ->
            List(300) { input.readNBytes(size).also { assertEquals(size, it.size) } }
        }
    }

    private inner class Take {
        val monitor = QualityMonitor(false).apply { start(0L, 70.0, Long.MAX_VALUE, manualExposure = true) }
        val analyzer = FrameAnalyzer()
        var n = 0L
        var target: Brief.Descriptors? = null
        val counts = mutableListOf<Int>()
        fun feed(pixels: ByteArray): LiveState {
            val ns = ++n * 100_000_000L
            val m = analyzer.analyze(LumaFrame(480, 270, pixels, ns))
            target?.let { counts.add(Brief.match(it, Brief.describe(m.small, m.smallWidth, m.smallHeight, m.keypoints))) }
            monitor.addFrame(m, MotionSnapshot(), ns, exposureNs = 4_000_000L)
            return monitor.live
        }
    }

    @Test
    fun classroomLossAndReturn() {
        assumeTrue("Run tools/classroom_frames.py first", clip.isFile)
        val straight = Take()
        val control = frames.map { straight.feed(it) }
        println("Unmodified clip, gap flags = ${control.count { Issue.FRAME_GAP in it.issues }} / ${control.size}")
        val extra = control.count { it.recoveryView != null }
        var retained = 0
        var matched = 0
        var falseMatches = 0
        for (cut in listOf(40, 80, 120, 160, 200, 240)) {
            val take = Take()
            for (i in cut - 30 until cut) take.feed(frames[i])
            repeat(20) { take.feed(covered) }
            val lost = take.monitor.live
            take.target = lost.recoveryView?.let { Brief.describe(it.small, it.smallWidth, it.smallHeight, it.keypoints) }
            val other = (cut + 120) % 240
            val different = List(60) { take.feed(frames[other + it]) }
            val returned = List(20) { take.feed(frames[cut + it]) }
            println("Scores: wrong max ${take.counts.take(60).maxOrNull()}, return ${take.counts.takeLast(20)}")
            if (lost.recoveryView != null && different.all { it.recoveryView === lost.recoveryView }) retained++
            if (different.any { it.coach.title == "View matched" }) falseMatches++
            if (returned.any { it.coach.title == "View matched" }) matched++
            println("Cut at ${cut / 10.0}s, blocked: ${lost.coach.title}, other: ${different.last().coach.title} ${different.last().liveScore}%, return: ${returned.last().coach.title}")
        }
        println("Prompts on untouched frames: $extra / 300. Retained: $retained / 6. Wrong matches: $falseMatches / 6. Returns: $matched / 6")
        assertEquals(0, extra)
        assertEquals(6, retained)
        assertEquals(0, falseMatches)
        assertTrue("Expected most returns to match", matched >= 5)
    }
}
