package com.rpk.nammacapture.quality

import com.rpk.nammacapture.analysis.FrameMetrics
import com.rpk.nammacapture.settings.Rules

/** Problems the app watches for while recording, most harmful first. [window] is how long (s) it must hold to show. */
enum class Issue(val title: String, val fix: String, val priority: Int, val window: Double = Rules.BLUR_MIN_S) {
    LOCK_LOST("Camera changed by itself", "Stop and film this part again", 100),
    SIDEWAYS("Phone is upright", "Turn the phone sideways: film in landscape", 95),
    FAST_TURN("Turning too fast", "Slow down: a quarter turn in about {q} seconds", 90),
    BLUR("Frames are blurry", "Move slower and steadier; more light helps", 86),
    FRAME_GAP("No usable frames", "Slow down and keep corners or furniture in view", 85),
    LOW_DETAIL("Plain wall in view", "Aim at corners, doors or furniture", 80),
    MOTION_BLUR_RISK("Turning a little fast", "Ease off: a quarter turn in about {q} seconds", 78),
    LOW_OVERLAP("Losing overlap", "Smaller steps: keep part of the last view in frame", 75),
    MOVING_OBJECT("Something is moving in view", "A person or a fan: wait for it, or film past it", 70, Rules.MOVING_MIN_S),
    SHAKY("Shaky", "Hold the phone with both hands, elbows in", 62),
    EXPOSURE_JUMP("Brightness jumped", "Exposure may have unlocked: avoid pointing at windows or lamps", 60),
    STRAIGHT_UP("Pointing straight up", "Tilt down: film the wall–ceiling line, not the bare ceiling", 58, Rules.STRAIGHT_MIN_S),
    STRAIGHT_DOWN("Pointing straight down", "Tilt up: film the floor at a slant", 58, Rules.STRAIGHT_MIN_S),
    TILTED("Phone tilted", "Keep the phone level", 55, Rules.TILT_MIN_S),
    HEIGHT_BOBBING("Phone moving up and down", "Hold it at a steady height while you walk", 50),
    LOW_TOO_LONG("Low pass is long enough", "Back to eye level for the main pass", 45),
    DARK("Too dark", "Turn the lights on", 40),
    BACKLIT(WalkGuide.LIGHT, WalkGuide.EDGE, 44),
    BRIGHT(WalkGuide.GLARE, WalkGuide.EDGE, 38),
    DROPPED_FRAMES("Phone is dropping frames", "Close other apps", 35),
}

enum class CoachLevel { GOOD, INFO, WARN, BAD }

/** The one message on screen: what is happening and what to do. */
data class Coach(val level: CoachLevel, val title: String, val fix: String = "")

data class CheckItem(val title: String, val done: Boolean, val detail: String, val optional: Boolean = false)

data class LiveState(
    val recording: Boolean = false,
    val elapsedSec: Double = 0.0,
    /** Share of the last 5 seconds that is keyframe-worthy, 0..100. */
    val liveScore: Int = 0,
    /** Share of the whole take that is keyframe-worthy, 0..100. */
    val overallScore: Int = 0,
    val coach: Coach = Coach(CoachLevel.INFO, "Getting the camera ready"),
    /** A big red warning (lens or exposure changed by itself), or null. */
    val alarm: String? = null,
    val issues: Set<Issue> = emptySet(),
    /** A recent clear view to match after tracking failed. Never saved separately. */
    val recoveryView: FrameMetrics? = null,
    /** Coverage per (band, sector), 0..1, index band * SECTORS + sector. */
    val coverage: FloatArray = FloatArray(Rules.SECTORS * 3),
    val headingSector: Int = 0,
    val band: Int = Rules.BAND_EYE,
    /** Eye-level directions not filmed yet. */
    val directionsLeft: Int = Rules.EYE_SECTORS_NEEDED,
    val checklist: List<CheckItem> = emptyList(),
    val rollDeg: Float = 0f,
    val pitchDeg: Float = 0f,
    /** Gyroscope turning speed, degrees per second, and the target and red limits at this shutter. */
    val turnDegS: Float = 0f,
    val turnTarget: Float = Rules.TARGET_TURN.toFloat(),
    val turnFast: Float = Rules.FAST_TURN.toFloat(),
    val heightM: Float = Float.NaN,
    /** The rough walked path (x0, y0, x1, y1 ...) in metres, start at 0,0. */
    val path: FloatArray = FloatArray(0),
    val backAtStart: Boolean = false,
    /** Current proximity, independent of the historical loop-closure result. */
    val showStart: Boolean = false,
    val loopClosed: Boolean = false,
    /** 0..1: how strongly the current view matches the starting view. */
    val loopStrength: Float = 0f,
    /** 0..1 progress of the doorway pause in progress, or null. */
    val doorwayHold: Float? = null,
    val passProgress: Float? = null,
    val doorways: Int = 0,
    val analysisHz: Double = 0.0,
    /** True when the phone has no barometer and height is only estimated from the accelerometer. */
    val heightEstimated: Boolean = false,
    /** The raw numbers of the latest analysed frame (for the debug overlay). */
    val debug: TimelineRow? = null,
    /** Before recording: nothing stops a good start. */
    val ready: Boolean = false,
)

/**
 * Everything the app measured and decided for one analysed frame: one row of <clip>_timeline.csv. [t] is seconds into
 * the video (the frame's own camera timestamp against the first recorded frame).
 */
data class TimelineRow(
    val t: Double,
    val sharpness: Double,
    val sharpRel: Double,
    val corners: Int,
    val trackedShare: Double,
    val flowPx: Double,
    val turnDegS: Double,
    val shakeDegS: Float,
    val rollDeg: Float,
    val pitchDeg: Float,
    val headingDeg: Float,
    val heightM: Float,
    val heightSource: String,
    val bounceMs2: Float,
    val luma: Double,
    val whiteShare: Double,
    val movingBlocks: Int,
    val blockCount: Int,
    val blurPxPredicted: Double,
    val warnings: List<Issue>,
    val livePct: Int,
    val exposureNs: Long,
    val iso: Int,
    val focusDiopters: Float,
    val droppedFrames: Int,
    val analysisHz: Double,
    val steps: Int,
    val hwSteps: Int = -1,
    val pathX: Float,
    val pathY: Float,
)

enum class Verdict(val title: String, val subtitle: String) {
    USABLE("Usable", "Good to build: no weak spots found"),
    WEAK_SPOTS("Usable with weak spots", "Buildable; the flagged parts will come out thinner or softer"),
    REFILM("Re-film needed", "This take would waste hours of building: film it again"),
}

data class Finding(
    val refilm: Boolean,
    val title: String,
    val detail: String,
    val fix: String,
    val times: List<Pair<Double, Double>> = emptyList(),
)

/** The end-of-capture judgement and the numbers behind it. */
data class Assessment(
    val verdict: Verdict,
    val score: Int,
    val durationSec: Double,
    val findings: List<Finding>,
    val checklist: List<CheckItem>,
    val numbers: Map<String, Any>,
)

fun clock(seconds: Double): String {
    val s = seconds.coerceAtLeast(0.0).toInt()
    return "%d:%02d".format(s / 60, s % 60)
}
