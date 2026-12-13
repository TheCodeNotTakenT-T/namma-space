package com.rpk.nammacapture.quality

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNotEquals
import org.junit.Assert.assertSame
import org.junit.Assert.assertTrue
import org.junit.Test

class RecordingResultTest {
    private val clean = Assessment(Verdict.USABLE, 100, 90.0, emptyList(), emptyList(), emptyMap())

    @Test
    fun aHealthyAnalysisStreamCannotHideARecorderFailure() {
        for (problem in listOf("Recorder failed", "File reached its size limit", "App went to background", "Recorder could not stop")) {
            val result = clean.withRecordingResult(saved = true, interruption = problem)
            assertEquals(Verdict.REFILM, result.verdict)
            assertEquals(problem, result.findings.first().detail)
            assertTrue(result.findings.first().refilm)
        }
        assertEquals("No video was saved", clean.withRecordingResult(saved = false, interruption = null).findings.first().title)
        assertSame(clean, clean.withRecordingResult(saved = true, interruption = null))
    }

    @Test
    fun repeatedRetakesStayDistinctWithinTheClipNameLimit() {
        assertEquals("R09_Hall_take2", retakeName("R09_Hall"))
        assertEquals("R09_Hall_take3", retakeName("R09_Hall_take2"))
        val long = "X".repeat(60)
        val second = retakeName(long)
        val third = retakeName(second)
        assertNotEquals(long, second)
        assertNotEquals(second, third)
        assertEquals(60, second.length)
        assertEquals(60, third.length)
    }
}
