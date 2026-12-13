package com.rpk.nammacapture.camera

import com.rpk.nammacapture.analysis.FrameMetrics
import com.rpk.nammacapture.sensors.MotionSnapshot
import com.rpk.nammacapture.settings.LightMode
import com.rpk.nammacapture.settings.Rules
import com.rpk.nammacapture.quality.Coach
import com.rpk.nammacapture.quality.CoachLevel
import kotlin.math.abs

enum class Phase { IDLE, WAIT, TURN, READY, METERING }

enum class SkipReason(val cue: String) {
    MANUAL("Manual skips the check. Aim, then record."),
    CAMERA_AUTO("Auto only. Aim across the room."),
    NO_HEADING("No heading. Aim across the room."),
    NO_METER("No light readings. Aim across the room."),
    NO_PREVIEW("No preview data. Aim across the room."),
    USER("Check skipped. Aim, then record."),
}

data class SurveyState(
    val phase: Phase = Phase.IDLE,
    val mask: Int = 0,
    val sector: Int = 0,
    val skip: SkipReason? = null,
    val tooFast: Boolean = false,
) {
    val count get() = mask.countOneBits()
    val checking get() = phase == Phase.WAIT || phase == Phase.TURN || phase == Phase.READY

    fun coach(): Coach = when (phase) {
        Phase.WAIT -> Coach(CoachLevel.INFO, "Waiting for light readings", "Hold the phone level.")
        Phase.TURN -> Coach(if (tooFast) CoachLevel.WARN else CoachLevel.INFO, turnCue(),
            "$count of ${Rules.SECTORS} directions measured")
        Phase.READY -> if (skip != null) Coach(CoachLevel.WARN, skip.cue)
            else Coach(CoachLevel.INFO, "Light checked · $count/${Rules.SECTORS}", "Frame your start, then tap Record.")
        else -> error("No light check in progress")
    }

    /** Positive yaw is a right turn. Choose the nearest gap, including across north. */
    fun turnCue(): String {
        if (tooFast) return "Slow the turn"
        if (count < Rules.SECTORS / 2) return "Turn slowly around the room"
        fun missing(offset: Int) = mask and (1 shl ((sector + offset + Rules.SECTORS) % Rules.SECTORS)) == 0
        if (missing(0)) return "Hold here"
        for (n in 1..Rules.SECTORS / 2) {
            if (missing(n)) return "Turn right to the gap"
            if (missing(-n)) return "Turn left to the gap"
        }
        return "Light checked"
    }
}

/** One sweep. All transitions are serialised with cancellation. Only an explicit
 * confirmation on the ready screen can give the camera permission to start. */
class LightSurvey {
    private val room = RoomLight()
    @Volatile var state = SurveyState()
        private set
    private var lastDataMs = 0L
    private var missing = SkipReason.NO_PREVIEW
    private var lastYaw = Float.NaN
    private var lastYawMs = 0L
    private var dwellSince = 0L
    private var dwellSector = -1

    @Synchronized fun start(mode: LightMode, canSetExposure: Boolean, now: Long) {
        cancel()
        lastDataMs = now
        missing = SkipReason.NO_PREVIEW
        state = when {
            !canSetExposure -> SurveyState(Phase.READY, skip = SkipReason.CAMERA_AUTO)
            mode == LightMode.MANUAL -> SurveyState(Phase.READY, skip = SkipReason.MANUAL)
            else -> SurveyState(Phase.WAIT)
        }
    }

    @Synchronized fun cancel() {
        room.clear()
        lastYaw = Float.NaN
        dwellSector = -1
        state = SurveyState()
    }

    @Synchronized fun skip() {
        if (state.phase == Phase.TURN || state.phase == Phase.WAIT)
            state = state.copy(phase = Phase.READY, skip = SkipReason.USER)
    }

    /** The UI clock also runs when the camera never delivers a frame. */
    @Synchronized fun tick(now: Long) {
        if ((state.phase == Phase.WAIT || state.phase == Phase.TURN) && now - lastDataMs >= WAIT_MS)
            state = state.copy(phase = Phase.READY, skip = missing)
    }

    @Synchronized fun sample(now: Long, mo: MotionSnapshot, frame: FrameMetrics, ns: Long, iso: Int) {
        if (state.phase != Phase.WAIT && state.phase != Phase.TURN) return
        if (!mo.orientationKnown || !mo.yawRaw.isFinite() || ns <= 0 || iso <= 0 || frame.luma < 2) {
            missing = if (!mo.orientationKnown || !mo.yawRaw.isFinite()) SkipReason.NO_HEADING else SkipReason.NO_METER
            dwellSector = -1
            tick(now)
            return
        }
        lastDataMs = now
        missing = SkipReason.NO_PREVIEW
        val yaw = (mo.yawRaw % 360 + 360) % 360
        val k = (yaw * Rules.SECTORS / 360).toInt().coerceIn(0, Rules.SECTORS - 1)
        // A rotation vector is sufficient even without a gyroscope.
        val speed = when {
            mo.gyroKnown -> mo.turnDegS.toDouble()
            lastYaw.isNaN() -> 0.0
            else -> abs((yaw - lastYaw + 540) % 360 - 180) * 1000.0 / (now - lastYawMs).coerceAtLeast(1)
        }
        lastYaw = yaw
        lastYawMs = now
        val fast = speed > Rules.LIGHT_CHECK_FAST_TURN
        if (k != dwellSector || fast) {
            dwellSector = if (fast) -1 else k
            dwellSince = now
        }
        var mask = state.mask
        if (!fast && now - dwellSince >= 100L) {
            room.add(yaw, frame.luma, frame.highlight, ns, iso, frame.windowHighlight)
            mask = mask or (1 shl k)
        }
        state = SurveyState(if (mask.countOneBits() == Rules.SECTORS) Phase.READY else Phase.TURN, mask, k, tooFast = fast)
    }

    @Synchronized fun confirm(): Boolean {
        if (state.phase != Phase.READY) return false
        state = state.copy(phase = Phase.METERING)
        return true
    }

    // A partial sweep still protects observed highlights. With no samples
    // CameraController uses its settled meter reading at the chosen start.
    @Synchronized fun exposure(metered: Double): RoomExposure? =
        if (state.phase == Phase.METERING) room.choose(metered) else null

    companion object { const val WAIT_MS = 2500L }
}
