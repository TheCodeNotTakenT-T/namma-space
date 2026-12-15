package com.rpk.nammacapture.camera

import com.rpk.nammacapture.analysis.FrameAnalyzer
import com.rpk.nammacapture.analysis.LumaFrame
import com.rpk.nammacapture.sensors.MotionSnapshot
import com.rpk.nammacapture.settings.*
import org.junit.Assert.*
import org.junit.Test

class LightSurveyTest {
    private val frame = FrameAnalyzer().analyze(LumaFrame(320, 180, ByteArray(320 * 180) { 90 }, 0))
    private val survey = LightSurvey()
    private var now = 0L

    private fun look(k: Int, gyro: Boolean = true, speed: Float = 5f, heading: Boolean = true, iso: Int = 1600) {
        now += 100
        survey.sample(now, MotionSnapshot(yawRaw = k * 30f + 15f, turnDegS = speed,
            orientationKnown = heading, gyroKnown = gyro), frame, 10_000_000, iso)
    }

    private fun confirm(reason: SkipReason? = null) {
        val ready = survey.state
        assertEquals(Phase.READY, ready.phase)
        assertEquals(reason, ready.skip)
        if (reason != null) assertEquals(reason.cue, ready.coach().title)
        survey.tick(now + 60_000L)
        repeat(30) { look(4) }
        assertEquals("no timeout or pause may start or alter the take", ready, survey.state)
        assertTrue(survey.confirm())
        assertFalse("no second start", survey.confirm())
    }

    @Test fun manualHasAnExplicitStartAndResets() {
        val manual = ExposurePlan(LightMode.MANUAL)
        assertTrue(manual.label.startsWith("Manual"))
        assertEquals(LightMode.NORMAL, ExposurePlan().mode)
        assertEquals(LightMode.NORMAL, manual.nextTake().mode)
        survey.start(manual.mode, true, 0)
        confirm(SkipReason.MANUAL)
        assertNull(survey.exposure(1e10))
        survey.start(manual.nextTake().mode, true, now)
        assertEquals(Phase.WAIT, survey.state.phase)
    }

    @Test fun automaticModesNeedTwelveDirectionsAndATap() {
        for (mode in listOf(LightMode.NORMAL, LightMode.DIM, LightMode.VERY_DIM)) {
            survey.start(mode, true, now)
            assertFalse(survey.confirm())
            repeat(9) { k -> repeat(3) { look(k) } }
            repeat(100) { look(8) }
            assertEquals(9, survey.state.count)
            assertEquals(Phase.TURN, survey.state.phase)
            assertFalse(survey.confirm())
            for (k in 9..11) repeat(3) { look(k) }
            assertEquals(12, survey.state.count)
            confirm()
            assertEquals(12, survey.exposure(1e10)!!.directions)
        }
    }

    @Test fun slowSensorsAndGyrolessRotationStillGetAFullCheck() {
        survey.start(LightMode.NORMAL, true, 0)
        repeat(21) { look(0, heading = false) }
        assertEquals(Phase.WAIT, survey.state.phase)
        for (k in -6..5) repeat(4) { look(k, gyro = false) }
        confirm()
    }

    @Test fun timeoutsExplainTheirFallbackAndDoNotRecord() {
        for (reason in listOf(SkipReason.NO_HEADING, SkipReason.NO_METER, SkipReason.NO_PREVIEW)) {
            survey.start(LightMode.NORMAL, true, now)
            if (reason == SkipReason.NO_PREVIEW) {
                now += LightSurvey.WAIT_MS
                survey.tick(now)
            } else repeat(26) { look(0, heading = reason != SkipReason.NO_HEADING, iso = 0) }
            confirm(reason)
            assertNull(survey.exposure(1e10))
        }
    }

    @Test fun cameraWithoutManualControlUsesTheCameraMeter() {
        for (mode in LightMode.entries) {
            survey.start(mode, false, now)
            confirm(SkipReason.CAMERA_AUTO)
            assertNull(survey.exposure(1e10))
        }
    }

    @Test fun skippedPartialCheckUsesOnlyMeasuredDirectionsAndCancelClearsIt() {
        survey.start(LightMode.NORMAL, true, now)
        repeat(3) { look(3) }
        survey.skip()
        confirm(SkipReason.USER)
        assertEquals(1, survey.exposure(1e10)!!.directions)
        survey.start(LightMode.NORMAL, true, now)
        assertEquals(0, survey.state.count)
        survey.cancel()
        look(3)
        survey.tick(now + 6000)
        assertFalse(survey.confirm())
        assertEquals(Phase.IDLE, survey.state.phase)
    }

    @Test fun fastTurnsDoNotFillTheGap() {
        survey.start(LightMode.NORMAL, true, now)
        for (k in 1..11) repeat(3) { look(k) }
        assertTrue(survey.state.turnCue().contains("right"))
        repeat(5) { look(0, speed = 64f) }
        assertTrue(survey.state.tooFast)
        look(1)
        assertTrue(survey.state.turnCue().contains("left"))
        look(0)
        assertEquals("Hold here", survey.state.turnCue())
        assertFalse(survey.confirm())
        look(0)
        confirm()
    }
}
