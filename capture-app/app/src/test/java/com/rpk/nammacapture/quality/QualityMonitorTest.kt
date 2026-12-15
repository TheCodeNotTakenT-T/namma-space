package com.rpk.nammacapture.quality

import com.rpk.nammacapture.analysis.FrameMetrics
import com.rpk.nammacapture.sensors.MotionSnapshot
import com.rpk.nammacapture.settings.Rules
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

/** The live rules on synthetic takes: 15 analysed frames a second, sensors as given. */
class QualityMonitorTest {
    private val hz = 15
    private val start = 1_000_000_000L

    private fun frame(sharp: Double = 1000.0, corners: Int = 120, flowPx: Double = 3.0, luma: Double = 120.0,
                      moving: Int = 0, clipped: Double = 0.0, shadow: Double = 0.0, spread: Double = 0.0) = FrameMetrics(
        timestampNs = 0, dtSec = 1.0 / hz, sharpness = sharp, flowFrac = flowPx / 320, flowPx = flowPx,
        movingBlocks = moving, blockCount = 480, corners = corners, trackedShare = 0.9, luma = luma, clippedShare = clipped,
        small = ByteArray(0), smallWidth = 320, smallHeight = 180, keypoints = FloatArray(0),
        shadowShare = shadow, spreadX = spread, shiftX = flowPx,
    )

    private fun motion(turn: Float = 10f, pitch: Float = 0f, roll: Float = 0f) =
        MotionSnapshot(turnDegS = turn, pitchDeg = pitch, rollDeg = roll, orientationKnown = true, gyroKnown = true)

    private fun monitor() = QualityMonitor(hasBarometer = false).also { it.start(start, 70.0, Long.MAX_VALUE) }

    /** Feeds [seconds] of frames from time [from]; returns the time reached. */
    private fun QualityMonitor.run(from: Double, seconds: Double, exposureNs: Long = 4_000_000L,
                                   f: () -> FrameMetrics = { frame() }, m: () -> MotionSnapshot = { motion() }): Double {
        var t = from
        val n = (seconds * hz).toInt()
        repeat(n) {
            t += 1.0 / hz
            addFrame(f(), m(), start + (t * 1e9).toLong(), exposureNs)
        }
        return t
    }

    @Test
    fun steadyTakeShowsNoProblem() {
        val q = monitor()
        q.run(0.0, 10.0)
        assertTrue(q.live.issues.toString(), q.live.issues.isEmpty())
        assertEquals(100, q.live.liveScore)
        assertTrue("analysis rate ${q.live.analysisHz}", q.live.analysisHz >= Rules.ANALYSIS_MIN_HZ)
    }

    @Test
    fun turningAbove30IsRedAndAbove18IsASlowDownHint() {
        val q = monitor()
        var t = q.run(0.0, 6.0)
        t = q.run(t, 1.0, m = { motion(turn = 40f) })
        assertTrue(Issue.FAST_TURN in q.live.issues)
        assertEquals(CoachLevel.BAD, q.live.coach.level)
        q.run(t, 2.0, exposureNs = 1_000_000L, m = { motion(turn = 22f) })
        assertFalse(Issue.FAST_TURN in q.live.issues)
        assertEquals("A little slower", q.live.coach.title)
    }

    @Test
    fun predictedMotionBlurAbove1_5Px() {
        // 20 deg/s x 1/120 s x ~1371 px focal length (70 deg over 1920 px) = 4 px of smear
        val q = monitor()
        val t = q.run(0.0, 6.0)
        q.run(t, 1.0, exposureNs = 8_333_333L, m = { motion(turn = 20f) })
        assertTrue(Issue.MOTION_BLUR_RISK in q.live.issues)
        // 10 deg/s at 1/250 s = 0.96 px: fine
        val q2 = monitor()
        q2.run(0.0, 6.0, exposureNs = 4_000_000L, m = { motion(turn = 10f) })
        assertFalse(Issue.MOTION_BLUR_RISK in q2.live.issues)
    }

    @Test
    fun blurredStretchAgainstRollingMedian() {
        val q = monitor()
        var t = q.run(0.0, 8.0)
        t = q.run(t, 1.0, f = { frame(sharp = 400.0) })       // 40% of the median for 1 s
        assertTrue(Issue.BLUR in q.live.issues)
        q.run(t, 8.0)
        val a = q.finish(start + ((t + 8) * 1e9).toLong())
        assertTrue(a.findings.joinToString { it.title }, a.findings.any { it.title.startsWith("Blurry") })
    }

    @Test
    fun plainWallDarkAndMovingThings() {
        val q = monitor()
        var t = q.run(0.0, 6.0)
        t = q.run(t, 1.0, f = { frame(corners = 10) })
        assertTrue(Issue.LOW_DETAIL in q.live.issues)
        t = q.run(t, 1.0, f = { frame(luma = 30.0) })
        assertTrue(Issue.DARK in q.live.issues)
        q.run(t, 1.0, f = { frame(flowPx = 0.2, moving = 12) }, m = { motion(turn = 2f) })
        assertTrue(Issue.MOVING_OBJECT in q.live.issues)
    }

    @Test
    fun tiltAndPointingWaitForTheirWindows() {
        val q = monitor()
        var t = q.run(0.0, 6.0)
        t = q.run(t, 1.0, m = { motion(roll = 20f) })
        assertFalse("tilt shows only after 2 s", Issue.TILTED in q.live.issues)
        t = q.run(t, 2.0, m = { motion(roll = 20f) })
        assertTrue(Issue.TILTED in q.live.issues)
        q.run(t, 3.5, m = { motion(pitch = 75f) })
        assertTrue(Issue.STRAIGHT_UP in q.live.issues)
    }

    @Test
    fun lensOrExposureChangeIsABigRedAlarmAndARefilm() {
        val q = monitor()
        val t = q.run(0.0, 5.0)
        q.addFrameStatus("The lens changed by itself", 0, start + (t * 1e9).toLong())
        val t2 = q.run(t, 0.5)
        assertEquals("The lens changed by itself", q.live.alarm)
        q.run(t2, 6.0)
        assertNull(q.live.alarm)
        val a = q.finish(start + ((t2 + 6) * 1e9).toLong())
        assertEquals(Verdict.REFILM, a.verdict)
    }

    @Test
    fun brightnessJumpIsWarnedOnce() {
        val q = monitor()
        var t = q.run(0.0, 5.0, m = { motion(turn = 2f) })
        t = q.run(t, 0.7, f = { frame(luma = 40.0 + 0.0) }, m = { motion(turn = 2f) })
        // 120 -> 40 is 1.6 stops
        assertTrue(Issue.EXPOSURE_JUMP in q.live.issues)
        t = q.run(t, 6.0, m = { motion(turn = 2f) })     // jumps back up: counted, not shown again
        assertFalse(Issue.EXPOSURE_JUMP in q.live.issues)
        val a = q.finish(start + (t * 1e9).toLong())
        assertTrue(a.findings.any { it.title.startsWith("Brightness jumped") })
    }

    @Test
    fun everyAnalysedFrameGivesATimelineRowAtItsVideoTime() {
        val q = monitor()
        val row = q.addFrame(frame(), motion(turn = 40f), start + 2_500_000_000L, 4_000_000L, iso = 640, focusDiopters = 0.5f)!!
        assertEquals(2.5, row.t, 1e-9)
        assertEquals(640, row.iso)
        assertEquals(0.5f, row.focusDiopters)
        assertEquals("none", row.heightSource)
        assertEquals(row, q.live.debug)
        val q2 = QualityMonitor(hasBarometer = false)
        assertNull("no rows before recording", q2.addFrame(frame(), motion(), start, 4_000_000L))
    }

    @Test
    fun withoutABarometerTheEstimatedHeightCatchesBobbing() {
        val q = monitor()
        var i = 0
        val t = q.run(0.0, 6.0, m = {
            i++
            // +-0.2 m up and down about once a second, estimated from the accelerometer
            MotionSnapshot(turnDegS = 10f, orientationKnown = true, gyroKnown = true, heightEstimated = true,
                heightM = if ((i / 7) % 2 == 0) 0.2f else -0.2f)
        })
        assertTrue(Issue.HEIGHT_BOBBING in q.live.issues)
        assertTrue(q.live.heightEstimated)
        assertEquals("estimated", q.live.debug!!.heightSource)
        val a = q.finish(start + (t * 1e9).toLong())
        assertEquals("estimated from accelerometer (bobbing only)", a.numbers["height_source"])
    }

    // ------------------------------------------------------------ fixes from the 11 Dec test takes (R04, R05)

    @Test
    fun turnTargetFollowsTheShutter() {
        val q = monitor()
        var t = q.run(0.0, 6.0, exposureNs = 10_000_000L, m = { motion(turn = 5f) })
        assertTrue(q.live.issues.toString(), q.live.issues.isEmpty())
        assertTrue("target ${q.live.turnTarget}", q.live.turnTarget in 8f..10f)       // 1/100 s: about a quarter turn in 10 s
        t = q.run(t, 2.0, exposureNs = 10_000_000L, m = { motion(turn = 13f) })
        assertTrue(Issue.MOTION_BLUR_RISK in q.live.issues)
        assertTrue(q.live.coach.fix, q.live.coach.fix.contains("10 seconds"))
        q.run(t, 1.0, exposureNs = 10_000_000L, m = { motion(turn = 25f) })
        assertTrue(Issue.FAST_TURN in q.live.issues)
    }

    @Test
    fun previewPredictsHowDarkTheLockedVideoWillBe() {
        val q = QualityMonitor(hasBarometer = false)
        q.lightCeiling = 10_000_000.0 * 3200
        // The preview looks fine (auto exposure at 1/15 s, ISO 12800), but 1/100 s at ISO 3200 gathers 1/27 of that light.
        repeat(30) { q.addFrame(frame(luma = 120.0), motion(turn = 2f), start + it * 66_000_000L, 66_000_000L, 12800) }
        assertEquals("Too dark to film", q.live.coach.title)
        repeat(30) { q.addFrame(frame(luma = 120.0), motion(turn = 2f), start + it * 66_000_000L, 10_000_000L, 1600) }
        assertEquals("Ready", q.live.coach.title)
    }

    @Test
    fun aLockedExposureNeverReportsABrightnessJump() {
        val q = QualityMonitor(hasBarometer = false).also { it.start(start, 70.0, Long.MAX_VALUE, manualExposure = true) }
        var t = q.run(0.0, 6.0, m = { motion(turn = 2f) })
        t = q.run(t, 2.0, f = { frame(luma = 200.0) }, m = { motion(turn = 2f) })   // a lamp comes into view
        assertFalse(Issue.EXPOSURE_JUMP in q.live.issues)
        assertTrue(q.finish(start + (t * 1e9).toLong()).findings.none { it.title.startsWith("Brightness jumped") })
    }

    @Test
    fun pointingDownEarlyIsNudgedUpToEyeLevel() {
        val q = monitor()
        q.run(0.0, 12.0, m = { motion(turn = 5f, pitch = -35f) })
        assertEquals("Lift the phone to eye level", q.live.coach.title)
    }

    @Test
    fun darknessStaysActionableAfterTheInitialWarning() {
        val q = monitor()
        var t = q.run(0.0, 4.0, f = { frame(luma = 20.0) }, m = { motion(turn = 5f) })
        assertEquals(Issue.DARK.title, q.live.coach.title)
        t = q.run(t, 10.0, f = { frame(luma = 20.0) }, m = { motion(turn = 5f) })
        assertTrue(Issue.DARK in q.live.issues)
        assertFalse(q.live.coach.title == Issue.DARK.title)
        assertEquals("Low light", q.live.coach.title)
        assertEquals(CoachLevel.WARN, q.live.coach.level)
        q.run(t, 1.0, f = { frame(luma = 20.0) }, m = { motion(turn = 45f) })
        assertEquals(Issue.FAST_TURN.title, q.live.coach.title)
        val a = q.finish(start + (t * 1e9).toLong())
        assertEquals(Verdict.REFILM, a.verdict)
        assertTrue(a.findings.any { it.refilm && it.title == "Too dark to build well" })
    }

    @Test fun noPraiseWhileEnteringGlareEvenBeforeTheSustainedWarning() {
        val q = monitor()
        val t = q.run(0.0, 9.0, m = { motion(turn = 4f) })
        assertEquals("Looking good", q.live.coach.title)
        q.run(t, 0.1, f = { frame(clipped = 0.12, shadow = 0.3) }, m = { motion(turn = 4f) })
        assertEquals(WalkGuide.LIGHT, q.live.coach.title)
        assertEquals(WalkGuide.EDGE, q.live.coach.fix)
    }

    @Test fun recentPoorQualityCannotGetPraiseDuringRecovery() {
        val q = monitor()
        var t = q.run(0.0, 9.0, m = { motion(turn = 4f) })
        t = q.run(t, 2.4, m = { motion(turn = 55f) })
        t = q.run(t, 1.0, m = { motion(turn = 4f) })
        assertTrue(q.live.liveScore.toString(), q.live.liveScore in 50..55)
        assertTrue(q.live.issues.isEmpty())
        assertEquals("Steady the phone", q.live.coach.title)
        q.run(t, 6.0, m = { motion(turn = 4f) })
        assertEquals("Looking good", q.live.coach.title)
    }

    // ------------------------------------------------------------ the Light setting

    @Test
    fun aDimTakeIsMinorWhenTheWalkerChoseADimLightSetting() {
        val q = monitor().also { it.dimChosen = true }
        val t = q.run(0.0, 14.0, f = { frame(luma = 20.0) }, m = { motion(turn = 3f) })
        val a = q.finish(start + (t * 1e9).toLong())
        assertTrue(a.findings.any { !it.refilm && it.title == "Very dark footage" })
        assertFalse(a.verdict == Verdict.REFILM)
    }

    @Test
    fun oneFiftiethHalvesTheTurnTarget() {
        val q = monitor()
        q.run(0.0, 6.0, exposureNs = 20_000_000L, m = { motion(turn = 6f) })
        assertTrue("target ${q.live.turnTarget}", q.live.turnTarget in 4f..5f)
        assertTrue(Issue.MOTION_BLUR_RISK in q.live.issues)
        assertTrue(q.live.coach.fix, q.live.coach.fix.contains("20 seconds"))
    }

    @Test
    fun aManualExposurePredictsItsOwnBrightnessBeforeRecording() {
        val q = QualityMonitor(hasBarometer = false)
        q.lightCeiling = 20_000_000.0 * 800          // manual 1/50 s at ISO 800
        q.lightExact = true
        q.dimChosen = true
        // Preview auto exposure 1/100 s ISO 400 shows luma 60: the manual setting gathers 4x the light, so it will be brighter.
        repeat(30) { q.addFrame(frame(luma = 60.0), motion(turn = 2f), start + it * 66_000_000L, 10_000_000L, 400) }
        assertEquals("Ready", q.live.coach.title)
    }

    // ------------------------------------------------------------ fixes from test take R09

    @Test
    fun verdictUsesTheRecordedHighlights() {
        fun take(white: Double): Assessment {
            val q = monitor()
            var t = 0.0
            for (pitch in listOf(0f, -30f, 30f)) for (k in 0 until 12)
                t = q.run(t, 4.0, f = { frame(clipped = white) }, m = {
                    MotionSnapshot(yawDeg = k * 30f + 15f, turnDegS = 5f, pitchDeg = pitch,
                        orientationKnown = true, gyroKnown = true)
                })
            q.loopEvidence(0, 10.0)
            repeat(2) { q.loopEvidence(Rules.LOOP_MATCHES, t + it) }
            return q.finish(start + (t * 1e9).toLong())
        }
        val clear = take(.025)
        assertEquals(clear.findings.toString(), Verdict.USABLE, clear.verdict)
        assertEquals(2.5, clear.numbers["peak_white_pct"])
        val clipped = take(.09)
        assertEquals(Verdict.WEAK_SPOTS, clipped.verdict)
        assertEquals(9.0, clipped.numbers["peak_white_pct"])
        assertTrue(clipped.findings.any { it.title.startsWith("Washed-out highlights") })
    }

    @Test fun verdictKeepsTheWorstViewAndCountsOnlyRecordedDimFrames() {
        val q = monitor()
        var t = q.run(0.0, 1.0, f = { frame(luma = 41.0) })
        t = q.run(t, 3.0, f = { frame(luma = Rules.DARK_LUMA, clipped = .02222) })
        t = q.run(t, 1.0, f = { frame(clipped = .0251) })
        val a = q.finish(start + (t * 1e9).toLong())
        assertEquals(2.51, a.numbers["peak_white_pct"])
        assertEquals(20.0, a.numbers["dim_frames_pct"])
        assertFalse("peak_white_pct" in monitor().finish(start).numbers)
    }

    @Test
    fun aWindowWashedOutInPartOfTheTakeIsReported() {
        val q = monitor()
        var t = q.run(0.0, 30.0)
        t = q.run(t, 10.0, f = { frame(clipped = 0.045) })          // R09: the window side, 4-5% pure white, nothing said
        val a = q.finish(start + (t * 1e9).toLong())
        assertTrue(a.findings.joinToString { it.title }, a.findings.any { !it.refilm && it.title.startsWith("Washed-out highlights") })
        val even = monitor()
        val end = even.run(0.0, 40.0)
        assertTrue(even.finish(start + (end * 1e9).toLong()).findings.none { it.title.startsWith("Washed-out") })
    }

    @Test
    fun aCoveredRoomAsksForACloserPassThenToStop() {
        val q = monitor()
        var t = 0.0
        for (pitch in listOf(0f, -30f, 30f)) for (k in 0 until 12)
            t = q.run(t, 0.8, m = { MotionSnapshot(yawDeg = k * 30f + 15f, turnDegS = 5f, pitchDeg = pitch, orientationKnown = true, gyroKnown = true) })
        t = q.run(t, 1.0, m = { motion(turn = 5f) })
        assertEquals(QualityMonitor.CLOSE_PASS, q.live.coach.title)
        q.run(t, Rules.CLOSE_PASS_S + 2, m = { motion(turn = 5f) })
        assertEquals(WalkGuide.BACK, q.live.coach.title)
    }

    @Test fun optionalPassReplacesTheLastFortySeconds() {
        assertEquals("Desk_take2", WalkGuide.clipName("Desk_SideViews_take2", false))
        assertEquals("Desk_take2_SideViews", WalkGuide.clipName("Desk_SideViews_take2", true))
        for (walk in listOf(true, false)) {
            val q = monitor()
            q.start(start, 70.0, Long.MAX_VALUE, sideViews = true)
            var t = 0.0
            for (pitch in listOf(0f, -30f, 30f)) for (k in 0 until 12)
                t = q.run(t, 0.8, f = { frame(spread = if (pitch == 0f) 2.0 else 0.0) }, m = {
                    MotionSnapshot(yawDeg = k * 30f + 15f, turnDegS = 5f, pitchDeg = pitch,
                        orientationKnown = true, gyroKnown = true)
                })
            assertEquals(WalkGuide.SIDE, q.live.coach.title)
            t = q.run(t, 4.0, f = { frame(spread = if (walk) 2.0 else 0.0) }, m = { motion(turn = 5f) })
            assertEquals(if (walk) WalkGuide.SEEN else WalkGuide.SIDE, q.live.coach.title)
            assertTrue(q.live.passProgress!! in 0f..1f)
            t = q.run(t, 40.0, m = { motion(turn = 5f) })
            assertEquals(WalkGuide.BACK, q.live.coach.title)
            assertNull(q.live.passProgress)
            val a = q.finish(start + (t * 1e9).toLong())
            val span = a.numbers["pass_end_s"] as Double - (a.numbers["pass_start_s"] as Double)
            assertEquals(40.0, span, .1)
            assertEquals(false, a.numbers["path_available"])
            assertTrue((a.numbers["walk_motion_s"] as Double) > 0)
            assertEquals(!walk, a.findings.any { it.title == WalkGuide.MISSED && !it.refilm })
        }
    }

    @Test fun contrastGuidanceMatchesTake() {
        val q = monitor()
        val t = q.run(0.0, 30.0, f = { frame(clipped = .04, shadow = .2) })
        assertEquals(WalkGuide.EDGE, q.live.coach.fix)
        assertTrue(q.finish(start + (t * 1e9).toLong()).findings.any { it.title == WalkGuide.LIGHT })
    }

    @Test
    fun startOverlayRequiresCoverageAndFreshProximityAndCanBeHidden() {
        val q = monitor()
        var t = q.run(0.0, 32.0, m = { motion(turn = 4f) })
        q.loopEvidence(0, 10.0)
        q.loopEvidence(28, t - .5)
        q.loopEvidence(28, t)
        t = q.run(t, .2)
        assertTrue(q.live.loopClosed)
        assertFalse("coverage missing", q.live.showStart)
        for (pitch in listOf(0f, -30f, 30f)) for (k in 0 until 12)
            t = q.run(t, 0.8, m = { MotionSnapshot(yawDeg = k * 30f + 15f, turnDegS = 5f, pitchDeg = pitch,
                orientationKnown = true, gyroKnown = true) })
        assertFalse("old closure is not proximity", q.live.showStart)
        q.loopEvidence(20, t)
        t = q.run(t, .5)
        assertFalse("single match", q.live.showStart)
        q.loopEvidence(20, t)
        t = q.run(t, .5)
        assertTrue("no steps or pressure required", q.live.showStart)
        assertTrue("leave time for the pass", q.live.passProgress != null)
        t = q.run(t, 2.0)
        assertFalse("stale match", q.live.showStart)
        q.loopEvidence(21, t - .5)
        q.loopEvidence(24, t)
        t = q.run(t, .2)
        assertTrue(q.live.showStart)
        q.hideStart()
        q.loopEvidence(26, t)
        q.run(t, .5)
        assertFalse(q.live.showStart)
        assertFalse(q.returning)
    }

    @Test fun pathCanOfferStartGuideWithoutDeclaringAVisualMatch() {
        val q = monitor()
        var t = 0.0
        for (pitch in listOf(0f, -30f, 30f)) for (k in 0 until 12)
            t = q.run(t, 1.0, m = { MotionSnapshot(yawDeg = k * 30f + 15f, turnDegS = 5f, pitchDeg = pitch,
                orientationKnown = true, gyroKnown = true, pathX = 4f, steps = 7) })
        assertFalse(q.live.showStart)
        q.run(t, 1.0, m = { MotionSnapshot(pathX = 1f, steps = 12) })
        assertTrue(q.live.showStart)
        assertFalse(q.live.loopClosed)
    }

    @Test
    fun aSilentStepChipDoesNotNag() {
        val q = monitor()
        val spin = { MotionSnapshot(turnDegS = 8f, orientationKnown = true, gyroKnown = true, hwStepsAvailable = true, hwSteps = 0) }
        q.run(0.0, 62.0, m = spin)
        assertEquals(WalkGuide.EYE, q.live.coach.title)
        q.run(62.0, 8.0, m = spin)
        assertFalse(q.live.coach.title == WalkGuide.EYE)
    }
}
