package com.rpk.nammacapture.quality

import com.rpk.nammacapture.analysis.FrameMetrics
import com.rpk.nammacapture.sensors.MotionSnapshot
import com.rpk.nammacapture.settings.Rules as R
import java.util.EnumMap
import kotlin.math.abs
import kotlin.math.hypot
import kotlin.math.ln
import kotlin.math.max
import kotlin.math.min
import kotlin.math.roundToInt
import kotlin.math.sqrt
import kotlin.math.tan

/**
 * Watches the take as it is filmed, 10-15 times a second, from the analysis stream and the motion sensors. Each problem
 * that holds for its window becomes the on-screen coaching; every flagged stretch is kept with its times; [finish] gives
 * the verdict. Every limit lives in settings/Settings.kt (Rules). Thread-safe: frames arrive on the analysis thread,
 * camera reports on the camera thread, the UI reads [live].
 */
class QualityMonitor(private val hasBarometer: Boolean) {

    private class Sample(val t: Double, val dt: Double, val luma: Double, val turn: Double, val flags: Int, val good: Boolean,
                         val height: Float)

    /** Runs of a flag in time, joined across short gaps (like capture_check._stretches). */
    private class Runs(private val merge: Double) {
        val closed = mutableListOf<DoubleArray>()
        private var start = Double.NaN
        private var last = Double.NaN

        fun feed(t: Double, flag: Boolean) {
            if (flag) {
                if (start.isNaN()) {
                    val prev = closed.lastOrNull()
                    if (prev != null && t - prev[1] <= merge) {
                        start = prev[0]
                        closed.removeAt(closed.size - 1)
                    } else start = t
                }
                last = t
            } else if (!start.isNaN()) {
                closed += doubleArrayOf(start, last)
                start = Double.NaN
            }
        }

        fun result(minLen: Double): List<Pair<Double, Double>> {
            val all = closed.toMutableList()
            if (!start.isNaN()) all += doubleArrayOf(start, last)
            return all.filter { it[1] - it[0] >= minLen }.map { it[0] to it[1] }
        }
    }

    private class Doorway(val markedAt: Double) {
        var held = 0.0
        var done = false
        var expired = false
    }

    private fun bit(issue: Issue) = 1 shl issue.ordinal
    private fun Int.has(issue: Issue) = this and bit(issue) != 0

    private var hfov = 70.0
    /** Exposure held manually and verified: brightness changes are then the scene (a lamp in view), never the camera. */
    private var exposureLocked = false
    /** Brightest the locked video can be: longest shutter x highest ISO (ns x ISO), for the dark check before recording. */
    @Volatile var lightCeiling = 0.0
    /** The ceiling is the exact light of a manual exposure (it can then be brighter than the preview, too). */
    @Volatile var lightExact = false
    /** The walker picked a darker-but-possible Light setting (Dim room, Very dim, Manual): dimness is not a re-film. */
    @Volatile var dimChosen = false
    private var completeAt = Double.NaN
    private var sideViews = false
    private var side = SideMotion()
    private var walk = SideMotion(horizontalOnly = false)
    private var walkHintAt = Double.NaN
    private var firstPassEnd = -1.0
    private var clearTime = 0.0
    private var turnTarget = R.TARGET_TURN
    private var turnFast = R.FAST_TURN
    private var shakeLimit = R.SHAKE
    private var turnedDeg = 0.0
    private var lowPitchRun = 0.0
    private var focalPx = 960.0 / tan(Math.toRadians(35.0))
    private var startNs = 0L
    private var lastT = 0.0
    @Volatile var recording = false
        private set
    @Volatile var returning = false
    private val history = ArrayDeque<Sample>()
    private val runs = EnumMap<Issue, Runs>(Issue::class.java)
    private var allT = DoubleArray(4096)
    private var allSharp = DoubleArray(4096)
    private var count = 0
    private var totalTime = 0.0
    private var goodTime = 0.0
    private var lowTime = 0.0
    private var lowRun = 0.0
    private var lastUsable = 0.0
    private val recovery = ViewRecovery()
    private val coverage = DoubleArray(R.SECTORS * 3)
    private val lumas = ArrayList<Float>()
    private val clips = ArrayList<Float>()
    private var lockEvents = mutableListOf<Pair<Double, String>>()
    private var droppedFrames = 0
    private var lastDropT = -100.0
    private val doorways = mutableListOf<Doorway>()
    private var lastReminder = 0.0
    private var reminderUntil = -1.0
    private var jumpWarned = false
    private var jumpShowUntil = -1.0
    private var leftStart = false
    private var loopHits = 0
    private var nearHits = 0
    private var lastStartMatch = -100.0
    private var startHidden = false
    @Volatile var loopClosed = false
        private set
    private var loopClosedAt = Double.NaN
    private var loopStrength = 0f
    private var leftByPath = false
    private var backAtStart = false
    private var backAtStartAt = -100.0
    private var maxDistance = 0f
    private val path = ArrayList<Float>()
    private var steps = 0
    /** Pedometer-chip steps this take, -1 when the phone has none or the permission was not given. */
    private var hwSteps = -1
    private val rateTimes = ArrayDeque<Double>()
    private var slowRateTime = 0.0
    private var thermal = 0
    private var maxThermal = 0
    private var fileBytes = 0L
    private var fileWarnBytes = Long.MAX_VALUE

    // preview (before recording)
    private var pLuma = Double.NaN
    private var pCorners = Double.NaN
    private var pClipped = 0.0

    @Volatile var live = LiveState()
        private set

    @Synchronized
    fun start(startNanos: Long, hfovDeg: Double, warnBytes: Long, manualExposure: Boolean = false, sideViews: Boolean = false) {
        this.sideViews = sideViews
        side = SideMotion()
        walk = SideMotion(horizontalOnly = false)
        walkHintAt = Double.NaN
        firstPassEnd = -1.0
        clearTime = 0.0
        exposureLocked = manualExposure
        completeAt = Double.NaN
        turnedDeg = 0.0
        lowPitchRun = 0.0
        hfov = if (hfovDeg in 30.0..130.0) hfovDeg else 70.0
        focalPx = 960.0 / tan(Math.toRadians(hfov / 2))   // focal length in pixels at 1920 wide
        startNs = startNanos
        lastT = 0.0
        history.clear()
        runs.clear()
        Issue.entries.forEach { runs[it] = Runs(if (it == Issue.EXPOSURE_JUMP) 1.0 else 0.3) }
        count = 0
        totalTime = 0.0
        goodTime = 0.0
        lowTime = 0.0
        lowRun = 0.0
        lastUsable = 0.0
        recovery.clear()
        coverage.fill(0.0)
        lumas.clear()
        clips.clear()
        lockEvents = mutableListOf()
        droppedFrames = 0
        lastDropT = -100.0
        doorways.clear()
        lastReminder = 0.0
        reminderUntil = -1.0
        jumpWarned = false
        jumpShowUntil = -1.0
        leftStart = false
        loopHits = 0
        nearHits = 0
        lastStartMatch = -100.0
        startHidden = false
        loopClosed = false
        loopClosedAt = Double.NaN
        loopStrength = 0f
        leftByPath = false
        backAtStart = false
        backAtStartAt = -100.0
        maxDistance = 0f
        path.clear()
        path += 0f
        path += 0f
        steps = 0
        hwSteps = -1
        rateTimes.clear()
        slowRateTime = 0.0
        maxThermal = thermal
        fileBytes = 0L
        fileWarnBytes = warnBytes
        returning = false
        recording = true
    }

    fun elapsed(nowNs: Long): Double = (nowNs - startNs) / 1e9

    // ================================================================ inputs

    @Synchronized
    fun addFrame(
        m: FrameMetrics, mo: MotionSnapshot, nowNs: Long, exposureNs: Long, iso: Int = 0, focusDiopters: Float = Float.NaN,
    ): TimelineRow? {
        if (!recording) {
            preview(m, mo, exposureNs, iso)
            return null
        }
        val t = elapsed(nowNs)
        if (t < 0) return null
        val dt = (t - lastT).coerceIn(0.0, 0.5)
        lastT = t

        // Analysis rate over the last 2 s.
        rateTimes.addLast(t)
        while (rateTimes.isNotEmpty() && rateTimes.first() < t - 2.0) rateTimes.removeFirst()
        val hz = if (t > 2.0) rateTimes.size / 2.0 else R.ANALYSIS_MAX_HZ
        if (hz < R.ANALYSIS_MIN_HZ) slowRateTime += dt

        // Sharpness against its own trailing 5 s median (the report recomputes it centred, +-5 s).
        if (count == allT.size) {
            allT = allT.copyOf(count * 2)
            allSharp = allSharp.copyOf(count * 2)
        }
        allT[count] = t
        allSharp[count] = m.sharpness
        count++
        var from = count - 1
        while (from > 0 && allT[from - 1] >= t - R.SHARP_WINDOW_S) from--
        val median = median(allSharp, from, count)
        val rel = m.sharpness / max(median, 1e-9)

        val flowDeg = if (m.flowFrac.isNaN() || m.dtSec <= 0) Double.NaN else m.flowFrac / m.dtSec * hfov
        val turn = if (mo.gyroKnown) mo.turnDegS.toDouble() else if (flowDeg.isNaN()) 0.0 else flowDeg
        val blurPx = Math.toRadians(turn) * (exposureNs / 1e9) * focalPx
        if (exposureNs > 0) {
            turnTarget = Math.toDegrees(R.MOTION_BLUR_PX / ((exposureNs / 1e9) * focalPx)).coerceIn(R.TARGET_TURN_MIN, R.TARGET_TURN_MAX)
            turnFast = (turnTarget * R.FAST_TURN_FACTOR).coerceIn(R.FAST_TURN_MIN, R.FAST_TURN_MAX)
            shakeLimit = (R.SHAKE * R.SHAKE_REF_EXPOSURE_NS / exposureNs).coerceIn(R.SHAKE_MIN, R.SHAKE_MAX)
        }

        var flags = 0
        fun set(issue: Issue, on: Boolean) {
            if (on) flags = flags or bit(issue)
        }
        set(Issue.BLUR, t > 1.0 && rel < R.BLUR_REL)
        set(Issue.FAST_TURN, turn > turnFast)
        set(Issue.MOTION_BLUR_RISK, exposureNs > 0 && blurPx > R.MOTION_BLUR_PX && turn <= turnFast)
        val lowDetail = m.corners < R.LOW_DETAIL || (t > 0.3 && m.flowFrac.isNaN())
        set(Issue.LOW_DETAIL, lowDetail)
        set(Issue.LOW_OVERLAP, t > 0.3 && !lowDetail && m.trackedShare < R.MIN_OVERLAP)
        val still = turn < R.MOVING_MAX_TURN && !m.flowFrac.isNaN() && m.flowPx <= R.MOVING_MAX_FLOW_PX
        set(Issue.MOVING_OBJECT, still && m.blockCount > 0 && m.movingBlocks >= R.MOVING_MIN_BLOCKS &&
            m.movingBlocks < R.MOVING_MAX_SHARE * m.blockCount)
        set(Issue.SHAKY, mo.gyroKnown && mo.shakeDegS > shakeLimit)
        val old = history.lastOrNull { it.t <= t - R.EXPOSURE_WINDOW_S }
        if (old != null) {
            val stops = abs(log2(max(m.luma, 1.0)) - log2(max(old.luma, 1.0)))
            val recent = history.filter { it.t >= t - R.EXPOSURE_WINDOW_S }
            val steady = (recent.sumOf { it.turn } + turn) / (recent.size + 1) < R.STEADY_TURN
            set(Issue.EXPOSURE_JUMP, !exposureLocked && stops > R.EXPOSURE_STOPS && steady)
        }
        val sideways = mo.orientationKnown && abs(mo.rollDeg) > R.SIDEWAYS && abs(mo.pitchDeg) < 60f
        set(Issue.SIDEWAYS, sideways)
        set(Issue.TILTED, mo.orientationKnown && !sideways && abs(mo.rollDeg) > R.TILT && abs(mo.pitchDeg) < 60f)
        set(Issue.STRAIGHT_UP, mo.orientationKnown && mo.pitchDeg > R.STRAIGHT_PITCH)
        set(Issue.STRAIGHT_DOWN, mo.orientationKnown && mo.pitchDeg < -R.STRAIGHT_PITCH)

        val heightKnown = hasBarometer && !mo.heightM.isNaN()
        val estimated = !hasBarometer && mo.heightEstimated && !mo.heightM.isNaN()
        val low = heightKnown && mo.heightM < R.LOW_HEIGHT_M
        if (low) {
            lowTime += dt
            lowRun += dt
        } else lowRun = 0.0
        set(Issue.LOW_TOO_LONG, low && (lowRun > R.LOW_MAX_S || (t > 30 && lowTime > R.LOW_SHARE_LIMIT * t)))
        val heightWindow = if (estimated) R.HEIGHT_EST_WINDOW_S else R.HEIGHT_WINDOW_S
        val heights = history.filter { it.t >= t - heightWindow && !it.height.isNaN() }.map { it.height.toDouble() }
        val heightSpread = if ((heightKnown || estimated) && heights.size > 20) std(heights) else 0.0
        set(Issue.HEIGHT_BOBBING, (heightKnown && heightSpread > R.HEIGHT_BOB_M) ||
            (estimated && heightSpread > R.HEIGHT_EST_BOB_M) || mo.bounceMs2 > R.BOUNCE_MS2)
        set(Issue.DARK, m.luma < R.DARK_LUMA)
        set(Issue.BRIGHT, m.clippedShare > R.CLIPPED_PART)
        set(Issue.BACKLIT, m.clippedShare > R.CLIPPED_PART && m.shadowShare >= .20)

        val bad = listOf(Issue.BLUR, Issue.FAST_TURN, Issue.LOW_DETAIL, Issue.LOW_OVERLAP, Issue.SHAKY, Issue.EXPOSURE_JUMP)
        val good = bad.none { flags.has(it) } && !sideways
        // A hole in the frame sequence is a stretch with nothing the camera solve can place: blurred, smeared, plain or
        // lost. Sharpness against the trailing median alone also dips whenever the view changes from a patterned
        // fabric to a wall, which flagged sharp footage (11 Dec: flagged frames 0.73 of the local best, the rest 0.76).
        if (good) lastUsable = t
        set(Issue.FRAME_GAP, t - lastUsable > R.FRAME_GAP_S)
        set(Issue.LOCK_LOST, lockEvents.lastOrNull()?.let { t - it.first < R.ALARM_SHOW_S } == true)
        set(Issue.DROPPED_FRAMES, t - lastDropT < R.DROPPED_WARN_S)
        if (returning || flags.has(Issue.LOCK_LOST)) recovery.clear()
        else recovery.observe(m, t, good, lowDetail || flags.has(Issue.LOW_OVERLAP))

        for (issue in Issue.entries) runs.getValue(issue).feed(t, flags.has(issue))
        totalTime += dt
        if (good) goodTime += dt
        if (good && m.clippedShare <= R.CLIPPED_PART) clearTime += dt
        lumas += m.luma.toFloat()
        clips += m.clippedShare.toFloat()

        val sector = sectorOf(mo.yawDeg)
        val band = bandOf(mo.pitchDeg)
        if (good && mo.orientationKnown && band >= 0) coverage[band * R.SECTORS + sector] += dt
        if (mo.gyroKnown) turnedDeg += turn * dt
        lowPitchRun = if (mo.orientationKnown && mo.pitchDeg < R.EYE_PITCH_LOW) lowPitchRun + dt else 0.0
        if (good) walk.add(t, m)
        if (completeAt.isNaN() && roomComplete() && !returning) completeAt = t
        if (!completeAt.isNaN() && !returning && t - completeAt < R.CLOSE_PASS_S) {
            firstPassEnd = t
            if (sideViews) side.add(t, m)
        }

        // Doorway pause in progress, and the reminder to make one.
        doorways.lastOrNull()?.let { d ->
            if (!d.done && !d.expired) {
                val steady = (!mo.gyroKnown || mo.turnDegS < R.DOORWAY_STEADY) && !flags.has(Issue.BLUR)
                d.held = if (steady) d.held + dt else 0.0
                if (d.held >= R.DOORWAY_HOLD_S) d.done = true
                else if (t - d.markedAt > R.DOORWAY_WINDOW_S) d.expired = true
            }
        }
        val lastDoor = doorways.lastOrNull()?.markedAt ?: 0.0
        if (t - max(lastDoor, lastReminder) > R.DOOR_REMINDER_S) {
            lastReminder = t
            reminderUntil = t + R.REMINDER_SHOW_S
        }

        // Rough path and coming back to the start.
        steps = mo.steps
        hwSteps = if (mo.hwStepsAvailable) mo.hwSteps else -1
        val lx = path[path.size - 2]
        val ly = path[path.size - 1]
        if (hypot(mo.pathX - lx, mo.pathY - ly) > 0.3f && path.size < 4000) {
            path += mo.pathX
            path += mo.pathY
        }
        val distance = hypot(mo.pathX, mo.pathY)
        maxDistance = max(maxDistance, distance)
        if (distance > R.LEFT_START_M) {
            leftByPath = true
            backAtStart = false
        } else if (leftByPath && !backAtStart && distance < R.BACK_AT_START_M) {
            backAtStart = true
            backAtStartAt = t
        }

        history.addLast(Sample(t, dt, m.luma, turn, flags, good && m.clippedShare <= R.CLIPPED_PART,
            if (heightKnown || estimated) mo.heightM else Float.NaN))
        while (history.isNotEmpty() && history.first().t < t - R.HEIGHT_WINDOW_S) history.removeFirst()
        publish(t, mo, sector, band, hz)
        val row = TimelineRow(
            t = t, sharpness = m.sharpness, sharpRel = rel, corners = m.corners, trackedShare = m.trackedShare,
            flowPx = m.flowPx, turnDegS = turn, shakeDegS = mo.shakeDegS, rollDeg = mo.rollDeg, pitchDeg = mo.pitchDeg,
            headingDeg = mo.yawDeg, heightM = if (heightKnown || estimated) mo.heightM else Float.NaN,
            heightSource = if (heightKnown) "barometer" else if (estimated) "estimated" else "none",
            bounceMs2 = mo.bounceMs2, luma = m.luma, whiteShare = m.clippedShare, movingBlocks = m.movingBlocks,
            blockCount = m.blockCount, blurPxPredicted = blurPx, warnings = live.issues.sortedByDescending { it.priority },
            livePct = live.liveScore, exposureNs = exposureNs, iso = iso, focusDiopters = focusDiopters,
            droppedFrames = droppedFrames, analysisHz = hz, steps = mo.steps, hwSteps = if (mo.hwStepsAvailable) mo.hwSteps else -1, pathX = mo.pathX, pathY = mo.pathY,
        )
        live = live.copy(debug = row, heightEstimated = !hasBarometer)
        return row
    }

    /** A capture result reported that a lock let go (or the lens changed), or frames were dropped. */
    @Synchronized
    fun addFrameStatus(lockProblem: String?, dropped: Int, nowNs: Long) {
        if (!recording) return
        val t = elapsed(nowNs)
        if (lockProblem != null) {
            val last = lockEvents.lastOrNull()
            if (last == null || last.second != lockProblem || t - last.first > 1.0) lockEvents.add(t to lockProblem)
        }
        if (dropped > 0) {
            droppedFrames += dropped
            if (dropped >= 2) lastDropT = t
        }
    }

    /** PowerManager thermal status (0 none .. 6 shutdown). */
    @Synchronized
    fun setThermal(status: Int) {
        thermal = status
        if (recording) maxThermal = max(maxThermal, status)
    }

    @Synchronized
    fun setFileBytes(bytes: Long) {
        fileBytes = bytes
    }

    /** Matches between the current view and the starting view (BRIEF). */
    @Synchronized
    fun loopEvidence(matches: Int, t: Double) {
        if (!recording) return
        loopStrength = (matches.toFloat() / R.LOOP_MATCHES).coerceIn(0f, 1f)
        if (t > 8 && matches < R.LOOP_AWAY_MATCHES) leftStart = true
        if (leftStart && t > 30 && matches >= R.LOOP_NEAR_MATCHES) {
            nearHits = if (t - lastStartMatch <= 1.5) nearHits + 1 else 1
            lastStartMatch = t
        } else nearHits = 0
        if (leftStart && t > 30 && matches >= R.LOOP_MATCHES) {
            loopHits++
            if (loopHits >= 2 && !loopClosed) {
                loopClosed = true
                loopClosedAt = t
            }
        } else loopHits = 0
    }

    @Synchronized
    fun hideStart() {
        returning = false
        startHidden = true
        live = live.copy(showStart = false)
    }

    private fun nearStart(t: Double): Boolean {
        val visual = nearHits >= 2 && t - lastStartMatch in 0.0..1.5
        val pathReturn = backAtStart && t - backAtStartAt in 0.0..5.0
        return visual || pathReturn
    }

    @Synchronized
    fun skipRecovery() = recovery.clear()

    @Synchronized
    fun markDoorway(nowNs: Long) {
        if (!recording) return
        val current = doorways.lastOrNull()
        if (current != null && !current.done && !current.expired) return
        doorways += Doorway(elapsed(nowNs))
        reminderUntil = -1.0
    }

    // ================================================================ live state

    private fun preview(m: FrameMetrics, mo: MotionSnapshot, exposureNs: Long, iso: Int) {
        // The preview runs auto exposure, which brightens a dim room as far as it likes (slow shutter, very high ISO);
        // the locked video cannot go past lightCeiling. Predict how bright the recording will really be.
        val light = exposureNs.toDouble() * iso
        val ratio = when {
            lightCeiling <= 0 || light <= 0 -> 1.0
            lightExact -> lightCeiling / light
            else -> min(1.0, lightCeiling / light)
        }
        val frameLuma = min(255.0, m.luma * Math.pow(ratio, 1 / 2.2))
        pLuma = if (pLuma.isNaN()) frameLuma else pLuma + 0.2 * (frameLuma - pLuma)
        pCorners = if (pCorners.isNaN()) m.corners.toDouble() else pCorners + 0.2 * (m.corners - pCorners)
        pClipped += 0.2 * (m.clippedShare - pClipped)
        val coach = when {
            mo.orientationKnown && abs(mo.rollDeg) > R.SIDEWAYS -> Coach(CoachLevel.WARN, "Turn the phone sideways", "Film in landscape: the wider view overlaps more")
            pClipped > R.CLIPPED_PART && m.shadowShare >= .20 -> Coach(CoachLevel.WARN, WalkGuide.LIGHT, WalkGuide.SETUP)
            pLuma < R.VERY_DARK_LUMA && !dimChosen -> Coach(CoachLevel.BAD, "Too dark to film", "Turn on more lights, or choose Light: Dim room")
            pLuma < R.VERY_DARK_LUMA -> Coach(CoachLevel.WARN, "Still very dark", "More light helps most; turn very slowly")
            pLuma < R.DARK_LUMA && !dimChosen -> Coach(CoachLevel.WARN, "Dim room", "More light, or Light: Dim room, gives cleaner frames")
            pLuma < R.DARK_LUMA -> Coach(CoachLevel.WARN, "Dim room", "Turn slowly: the longer shutter smears faster")
            pClipped > R.CLIPPED_PART -> Coach(CoachLevel.WARN, WalkGuide.GLARE, WalkGuide.SETUP)
            mo.orientationKnown && abs(mo.rollDeg) > R.TILT -> Coach(CoachLevel.WARN, "Hold the phone level", "Both hands, at eye level")
            mo.orientationKnown && abs(mo.pitchDeg) > 25f -> Coach(CoachLevel.WARN, "Look straight ahead", "Start at eye level, not up or down")
            pCorners < R.LOW_DETAIL -> Coach(CoachLevel.WARN, "Plain wall in view", "Face a doorway with furniture and some floor in view")
            else -> Coach(CoachLevel.GOOD, "Ready", "Start at eye level, facing a doorway or furniture")
        }
        live = LiveState(
            recording = false, coach = coach, ready = coach.level == CoachLevel.GOOD,
            rollDeg = mo.rollDeg, pitchDeg = mo.pitchDeg, turnDegS = mo.turnDegS, heightM = mo.heightM,
            headingSector = sectorOf(mo.yawDeg), band = bandOf(mo.pitchDeg).coerceAtLeast(0), checklist = checklist(),
            heightEstimated = !hasBarometer,
        )
    }

    private fun publish(t: Double, mo: MotionSnapshot, sector: Int, band: Int, hz: Double) {
        val active = Issue.entries.filter { issue ->
            val recent = history.filter { it.t >= t - issue.window }
            recent.isNotEmpty() && recent.count { it.flags.has(issue) } >= R.ISSUE_MAJORITY * recent.size
        }.toMutableSet()
        // A brightness jump is said once per take; later jumps are only counted for the report.
        if (Issue.EXPOSURE_JUMP in active && !jumpWarned) {
            jumpWarned = true
            jumpShowUntil = t + R.EXPOSURE_WARN_S
        }
        if (t >= jumpShowUntil) active -= Issue.EXPOSURE_JUMP else active += Issue.EXPOSURE_JUMP

        val last5 = history.filter { it.t >= t - 5.0 }
        val window = last5.sumOf { it.dt }
        val liveScore = if (window > 0) 100 * last5.filter { it.good }.sumOf { it.dt } / window else 100.0
        val overall = if (totalTime > 0) 100 * clearTime / totalTime else 100.0
        val door = doorways.lastOrNull()?.takeIf { !it.done && !it.expired }
        val alarm = if (Issue.LOCK_LOST in active) lockEvents.lastOrNull()?.second else null
        val instruction = coach(active, t, door, sector, mo)
        // A first poorly lit frame can arrive before the sustained warning or score reacts.
        val latest = history.last().flags
        val message = when {
            instruction.level != CoachLevel.GOOD -> instruction
            latest.has(Issue.BACKLIT) -> Coach(CoachLevel.WARN, WalkGuide.LIGHT, WalkGuide.EDGE)
            latest.has(Issue.DARK) -> lowLight()
            latest.has(Issue.BRIGHT) -> Coach(CoachLevel.WARN, WalkGuide.GLARE, WalkGuide.EDGE)
            liveScore.roundToInt() < R.QUALITY_GOOD && instruction.title == "Looking good" ->
                Coach(CoachLevel.WARN, "Steady the phone", "Move slowly with edges in view.")
            liveScore.roundToInt() < R.QUALITY_GOOD -> instruction.copy(level = CoachLevel.INFO)
            else -> instruction
        }
        live = LiveState(
            recording = true, elapsedSec = t, liveScore = liveScore.roundToInt(), overallScore = overall.roundToInt(),
            coach = message, alarm = alarm, issues = active,
            recoveryView = recovery.target,
            coverage = FloatArray(coverage.size) { (coverage[it] / R.CELL_SECONDS).coerceIn(0.0, 1.0).toFloat() },
            headingSector = sector, band = band.coerceAtLeast(0), directionsLeft = (R.EYE_SECTORS_NEEDED - bandCounts().first).coerceAtLeast(0),
            checklist = checklist(), rollDeg = mo.rollDeg, pitchDeg = mo.pitchDeg, turnDegS = mo.turnDegS,
            turnTarget = turnTarget.toFloat(), turnFast = turnFast.toFloat(),
            heightM = mo.heightM, path = path.toFloatArray(), backAtStart = backAtStart,
            loopClosed = loopClosed, loopStrength = loopStrength,
            showStart = !startHidden && !completeAt.isNaN() && nearStart(t) && recovery.target == null && alarm == null,
            passProgress = if (!returning && t - completeAt in 0.0..R.CLOSE_PASS_S)
                ((t - completeAt) / R.CLOSE_PASS_S).toFloat() else null,
            doorwayHold = door?.let { (it.held / R.DOORWAY_HOLD_S).toFloat().coerceIn(0f, 1f) },
            doorways = doorways.size, analysisHz = hz, ready = true,
        )
    }

    private fun lowLight() = Coach(CoachLevel.WARN, "Low light", "Move slowly. Keep a lit edge in view.")

    private fun coach(active: Set<Issue>, t: Double, door: Doorway?, sector: Int, mo: MotionSnapshot): Coach {
        if (recovery.target != null && Issue.LOCK_LOST !in active && Issue.SIDEWAYS !in active && Issue.FAST_TURN !in active)
            return Coach(CoachLevel.BAD, "Lost overlap", "Match the view on the left")
        val worst = active.maxByOrNull { it.priority }
        // Confirm recovery once. Retain the most important correction in the same cue.
        if (recovery.matched(t) && worst !in listOf(Issue.LOCK_LOST, Issue.SIDEWAYS, Issue.FAST_TURN)) {
            val fix = when (worst) {
                null -> "Film that stretch again slowly."
                Issue.DARK -> lowLight().fix
                else -> fixOf(worst)
            }
            return Coach(if (worst == null) CoachLevel.INFO else CoachLevel.WARN, "View matched", fix)
        }
        if (worst != null) {
            if (worst == Issue.DARK && t >= R.DARK_COACH_S) return lowLight()
            val level = when {
                worst.priority >= 75 -> CoachLevel.BAD
                else -> CoachLevel.WARN
            }
            return Coach(level, worst.title, fixOf(worst))
        }
        if (door != null) return Coach(CoachLevel.INFO, "Doorway: hold here", "Look slowly into the next room")
        if (loopClosed && returning) return Coach(CoachLevel.GOOD, "Loop closed", "You can stop now")
        if (returning) return Coach(CoachLevel.INFO, WalkGuide.BACK, "Line up with the faint starting view")
        if (backAtStart && t - backAtStartAt < 5.0 && !loopClosed)
            return Coach(CoachLevel.GOOD, "Back near the start", "Face the way you started to close the loop")
        if (fileBytes > fileWarnBytes) return Coach(CoachLevel.INFO, "File nearly 4 GB", "Keep filming: a new file starts by itself")
        if (t < reminderUntil) return Coach(CoachLevel.INFO, "At a doorway?", "Pause 2.5 s, look into the next room, tap Doorway")
        if (t < 4) return Coach(CoachLevel.GOOD, WalkGuide.EYE, "Walk slowly along the walls at eye level")
        if (mo.turnDegS > turnTarget) return Coach(CoachLevel.INFO, "A little slower", "Aim for a quarter turn in ${quarterTurnS()} seconds")
        val (eye, floor, ceiling) = bandCounts()
        if (!completeAt.isNaN() && !returning && t - completeAt < R.CLOSE_PASS_S) {
            if (sideViews) return if (side.seenAt < 0) Coach(CoachLevel.INFO, WalkGuide.SIDE, WalkGuide.ACROSS)
                else Coach(CoachLevel.GOOD, WalkGuide.SEEN, "Show the same detail from the other side.")
            return Coach(CoachLevel.INFO, CLOSE_PASS, WalkGuide.PASS)
        }
        if (!completeAt.isNaN()) return when {
            loopClosed && nearStart(t) -> Coach(CoachLevel.GOOD, "Room covered", "You can stop now")
            !startHidden && nearStart(t) -> Coach(CoachLevel.INFO, WalkGuide.BACK, "Line up with the faint starting view")
            else -> Coach(CoachLevel.GOOD, WalkGuide.BACK, "Face the way you started, then stop.")
        }
        // The main pass is level: pointing down early on fills only the floor ring and "directions left" never moves
        // (R04 spent its first 4 minutes 30-40° down).
        if (eye < R.EYE_SECTORS_NEEDED && lowPitchRun > R.LOW_PITCH_NUDGE_S)
            return Coach(CoachLevel.WARN, "Lift the phone to eye level", "Film the walls level first; the floor pass comes after")
        // A blank wall can also hide parallax. Give one short reminder, never a forced retake.
        if (walk.seenAt < 0 && t > R.WALK_HINT_AFTER_S && turnedDeg > 360 && eye < R.EYE_SECTORS_NEEDED) {
            if (walkHintAt.isNaN()) walkHintAt = t
            if (t - walkHintAt < 5) return Coach(CoachLevel.INFO, WalkGuide.EYE, "Walk along the walls to show depth.")
        }
        if (t > R.DIRECTIONS_HINT_AFTER_S && eye < R.EYE_SECTORS_NEEDED) {
            directionHint(sector)?.let {
                return Coach(CoachLevel.INFO, "Not filmed yet: $it", "${R.EYE_SECTORS_NEEDED - eye} more for the eye-level loop")
            }
        }
        return when {
            eye >= R.EYE_SECTORS_NEEDED && floor < R.SLANT_SECTORS_NEEDED -> Coach(CoachLevel.INFO, WalkGuide.FLOOR, "Tilt down a little and turn slowly.")
            eye >= R.EYE_SECTORS_NEEDED && ceiling < R.SLANT_SECTORS_NEEDED -> Coach(CoachLevel.INFO, WalkGuide.HIGH, "Tilt up a little and turn slowly.")
            else -> Coach(CoachLevel.GOOD, "Looking good", "Keep moving slowly and smoothly")
        }
    }

    /** Where the nearest unfilmed eye-level direction is, relative to where the camera points now. */
    private fun directionHint(sector: Int): String? {
        var best: Int? = null
        for (k in 0 until R.SECTORS) {
            if (coverage[R.BAND_EYE * R.SECTORS + k] >= R.CELL_SECONDS) continue
            var d = k - sector
            while (d > R.SECTORS / 2) d -= R.SECTORS
            while (d < -R.SECTORS / 2) d += R.SECTORS
            if (best == null || abs(d) < abs(best)) best = d
        }
        val d = best ?: return null
        val deg = d * 360 / R.SECTORS
        return when {
            abs(deg) <= 30 -> "ahead"
            abs(deg) >= 150 -> "behind you"
            deg > 0 -> "to your right"
            else -> "to your left"
        }
    }

    /** Seconds for a quarter turn at the target speed. */
    private fun quarterTurnS(): Int {   // an easy number: whole seconds under 10, then multiples of 5
        val s = 90.0 / turnTarget
        return if (s < 10) s.roundToInt().coerceAtLeast(1) else (s / 5).roundToInt() * 5
    }

    private fun fixOf(issue: Issue) = issue.fix.replace("{q}", quarterTurnS().toString())

    /** Every pass the pipeline needs is filmed: eye level all round, the floor and the wall-ceiling line at a slant. */
    private fun roomComplete(): Boolean {
        val (eye, floor, ceiling) = bandCounts()
        return eye >= R.EYE_SECTORS_NEEDED && floor >= R.SLANT_SECTORS_NEEDED && ceiling >= R.SLANT_SECTORS_NEEDED
    }

    private fun bandCounts(): Triple<Int, Int, Int> {
        fun count(band: Int) = (0 until R.SECTORS).count { coverage[band * R.SECTORS + it] >= R.CELL_SECONDS }
        return Triple(count(R.BAND_EYE), count(R.BAND_FLOOR), count(R.BAND_CEILING))
    }

    private fun checklist(): List<CheckItem> {
        val (eye, floor, ceiling) = bandCounts()
        val held = doorways.count { it.done }
        return listOf(
            CheckItem(WalkGuide.EYE, eye >= R.EYE_SECTORS_NEEDED, "$eye/${R.SECTORS}"),
            CheckItem(WalkGuide.FLOOR, floor >= R.SLANT_SECTORS_NEEDED, "$floor/${R.SECTORS}"),
            CheckItem(WalkGuide.HIGH, ceiling >= R.SLANT_SECTORS_NEEDED, "$ceiling/${R.SECTORS}"),
            if (sideViews) CheckItem(WalkGuide.SIDE, side.seenAt >= 0, if (side.seenAt >= 0) WalkGuide.SEEN else WalkGuide.MISSED)
            else CheckItem(WalkGuide.CLOSE, firstPassEnd > completeAt, if (firstPassEnd > completeAt) "started" else "pending", optional = true),
        ) + (if (doorways.isEmpty()) emptyList() else listOf(
            CheckItem("Doorway pauses", held == doorways.size, "$held/${doorways.size}", optional = true),
        )) + listOf(
            CheckItem(WalkGuide.BACK, loopClosed, if (loopClosed) "closed" else if (backAtStart) "near" else "open"),
        )
    }

    // ================================================================ verdict

    @Synchronized
    fun finish(nowNs: Long, droppedTotal: Int? = null, cameraNotes: List<String> = emptyList()): Assessment {
        val duration = max(lastT, 0.0)
        recording = false
        recovery.clear()
        val findings = mutableListOf<Finding>()
        fun stretches(issue: Issue) = runs[issue]?.result(issue.window).orEmpty()
        fun seconds(list: List<Pair<Double, Double>>) = list.sumOf { it.second - it.first }
        val d = max(duration, 1e-9)

        if (lockEvents.isNotEmpty()) findings += Finding(
            true, "The camera changed by itself while filming",
            lockEvents.take(4).joinToString { "${it.second} at ${clock(it.first)}" },
            "Film again without leaving the app. If it happens again, this phone cannot hold its locks.",
            lockEvents.map { it.first to it.first },
        )
        if (duration < R.MIN_SECONDS) findings += Finding(true, "Too short", "Only ${duration.roundToInt()} s", "Film each room for 3–5 minutes")
        else if (duration < R.SHORT_SECONDS) findings += Finding(false, "Short clip", "Only ${duration.roundToInt()} s", "Film each room for 3–5 minutes")

        fun stretchFinding(issue: Issue, list: List<Pair<Double, Double>>, refilmShare: Double, label: String) {
            if (list.isEmpty()) return
            val s = seconds(list)
            val share = s / d
            findings += Finding(share > refilmShare, "$label for ${s.roundToInt()} s (${(100 * share).roundToInt()}%)", times(list), fixOf(issue), list)
        }
        val blur = centredBlurStretches()
        stretchFinding(Issue.BLUR, blur, R.REFILM_BLUR, "Blurry")
        stretchFinding(Issue.FAST_TURN, stretches(Issue.FAST_TURN), R.REFILM_FAST, "Turning too fast")
        stretchFinding(Issue.SIDEWAYS, stretches(Issue.SIDEWAYS), 0.10, "Phone held upright")
        stretchFinding(Issue.LOW_DETAIL, stretches(Issue.LOW_DETAIL), R.REFILM_LOW_DETAIL, "Plain walls in view")
        stretchFinding(Issue.FRAME_GAP, stretches(Issue.FRAME_GAP), R.REFILM_GAPS, "No usable frames")
        stretchFinding(Issue.LOW_OVERLAP, stretches(Issue.LOW_OVERLAP), R.REFILM_OVERLAP, "Weak overlap between views")
        stretchFinding(Issue.MOTION_BLUR_RISK, stretches(Issue.MOTION_BLUR_RISK), 2.0, "Turns that smear at this shutter")
        stretchFinding(Issue.MOVING_OBJECT, stretches(Issue.MOVING_OBJECT), 2.0, "Something moving in view")
        stretchFinding(Issue.SHAKY, stretches(Issue.SHAKY), 2.0, "Shaky")
        stretchFinding(Issue.TILTED, stretches(Issue.TILTED), 2.0, "Tilted")
        stretchFinding(Issue.STRAIGHT_UP, stretches(Issue.STRAIGHT_UP), 2.0, "Pointing straight up")
        stretchFinding(Issue.STRAIGHT_DOWN, stretches(Issue.STRAIGHT_DOWN), 2.0, "Pointing straight down")
        stretchFinding(Issue.HEIGHT_BOBBING, stretches(Issue.HEIGHT_BOBBING), 2.0, "Phone moving up and down")

        val jumps = runs[Issue.EXPOSURE_JUMP]?.result(0.0).orEmpty()
        if (jumps.isNotEmpty()) findings += Finding(
            jumps.size > R.REFILM_JUMPS, "Brightness jumped ${jumps.size}×",
            jumps.take(5).joinToString { "at ${clock(it.first)}" }, Issue.EXPOSURE_JUMP.fix, jumps,
        )
        val usable = if (totalTime > 0) goodTime / totalTime else 0.0
        if (duration >= R.MIN_SECONDS && usable < R.REFILM_USABLE) findings += Finding(
            true, "Only ${(100 * usable).roundToInt()}% of the footage is usable",
            "The camera solve would drop too many frames: the model splits or gets holes",
            "Film again slower, with more light and corners in view",
        )
        val medianLuma = lumas.sorted().getOrNull(lumas.size / 2)?.toDouble() ?: 255.0
        if (medianLuma < R.VERY_DARK_LUMA) findings += Finding(!dimChosen, if (dimChosen) "Very dark footage" else "Too dark to build well",
            "Median brightness ${medianLuma.roundToInt()}/255 (aim for 55 or more): noise and compression wipe out detail",
            "Turn on the room's main light, then film again")
        else if (medianLuma < R.DARK_LUMA) findings += Finding(false, "Dim footage", "Median brightness ${medianLuma.roundToInt()}/255 (aim for 55 or more)", Issue.DARK.fix)
        val medianClip = clips.sorted().getOrNull(clips.size / 2)?.toDouble() ?: 0.0
        val clippedShare = if (clips.isEmpty()) 0.0 else clips.count { it > R.CLIPPED_PART }.toDouble() / clips.size
        val backlit = stretches(Issue.BACKLIT)
        if (backlit.isNotEmpty()) findings += Finding(false, WalkGuide.LIGHT, WalkGuide.SETUP, WalkGuide.EDGE, backlit)
        else if (medianClip > R.CLIPPED || clippedShare > R.CLIPPED_TAKE_SHARE)
            findings += Finding(false, "${WalkGuide.GLARE} in ${(100 * clippedShare).roundToInt()}% of the take",
                WalkGuide.SETUP, WalkGuide.EDGE)
        if (sideViews && side.seenAt < 0)
            findings += Finding(false, WalkGuide.MISSED, WalkGuide.SIDE, WalkGuide.ACROSS)
        cameraNotes.forEach { findings += Finding(false, it, "", "") }
        if (hasBarometer && duration > 30 && lowTime / d > R.LOW_SHARE_LIMIT) findings += Finding(
            false, "Below eye level for ${(100 * lowTime / d).roundToInt()}% of the take",
            "The virtual visitor walks at the height the phone was mostly held", Issue.LOW_TOO_LONG.fix,
        )
        val (eye, floor, ceiling) = bandCounts()
        if (eye < R.EYE_SECTORS_NEEDED) findings += Finding(false, WalkGuide.EYE,
            "$eye of ${R.SECTORS} filmed", "Walk slowly along the walls at eye level")
        if (floor < R.SLANT_SECTORS_NEEDED) findings += Finding(false, WalkGuide.FLOOR,
            "$floor of ${R.SECTORS} directions", "Tilt down a little and turn slowly.")
        if (ceiling < R.SLANT_SECTORS_NEEDED) findings += Finding(false, WalkGuide.HIGH,
            "$ceiling of ${R.SECTORS} directions", "Tilt up a little and turn slowly.")
        if (!loopClosed) findings += Finding(false, WalkGuide.BACK,
            if (backAtStart) "The path came back near the start, but not to the starting view" else "The walk did not return to its start",
            "Face the way you started, then stop.")
        val rushed = doorways.count { it.expired }
        if (rushed > 0) findings += Finding(false, "$rushed doorway${if (rushed > 1) "s" else ""} not paused at", "",
            "Stop 2.5 s at each doorway and look slowly into the next room", doorways.filter { it.expired }.map { it.markedAt to it.markedAt })
        val dropped = droppedTotal ?: droppedFrames
        val expected = duration * 30
        if (expected > 0 && dropped > 0.01 * expected) findings += Finding(false, "$dropped frames dropped",
            "${(100 * dropped / expected).roundToInt()}% of the frames", Issue.DROPPED_FRAMES.fix)
        if (duration > 10 && slowRateTime > 0.25 * duration) findings += Finding(false, "Checks ran slower than 10 per second",
            "For ${slowRateTime.roundToInt()} s the phone could not keep up; warnings were thinner", "Close other apps")

        val verdict = when {
            findings.any { it.refilm } -> Verdict.REFILM
            findings.isNotEmpty() -> Verdict.WEAK_SPOTS
            else -> Verdict.USABLE
        }
        val numbers = linkedMapOf<String, Any>(
            "walk_motion_s" to walk.seenAt, "path_available" to (path.size > 2),
            "turn_limit_deg_s" to turnFast, "manual_exposure" to exposureLocked, "dim_chosen" to dimChosen,
            "clear_share" to r3(if (totalTime > 0) clearTime / totalTime else 0.0),
            "pass" to if (sideViews) WalkGuide.SIDE else WalkGuide.CLOSE,
            "pass_start_s" to if (completeAt.isNaN()) -1.0 else completeAt,
            "pass_end_s" to firstPassEnd, "side_seen_s" to side.seenAt,
            "backlit_s" to r1(seconds(backlit)),
            "duration_s" to r1(duration), "usable_share" to r3(usable), "analysed_frames" to count,
            "analysis_hz" to r1(if (duration > 0) count / duration else 0.0), "analysis_slow_s" to r1(slowRateTime),
            "blur_s" to r1(seconds(blur)),
            "fast_turn_s" to r1(seconds(stretches(Issue.FAST_TURN))),
            "motion_blur_risk_s" to r1(seconds(stretches(Issue.MOTION_BLUR_RISK))),
            "low_detail_s" to r1(seconds(stretches(Issue.LOW_DETAIL))),
            "frame_gap_s" to r1(seconds(stretches(Issue.FRAME_GAP))),
            "low_overlap_s" to r1(seconds(stretches(Issue.LOW_OVERLAP))),
            "moving_object_s" to r1(seconds(stretches(Issue.MOVING_OBJECT))),
            "tilted_s" to r1(seconds(stretches(Issue.TILTED))),
            "straight_up_s" to r1(seconds(stretches(Issue.STRAIGHT_UP))),
            "straight_down_s" to r1(seconds(stretches(Issue.STRAIGHT_DOWN))),
            "height_bobbing_s" to r1(seconds(stretches(Issue.HEIGHT_BOBBING))),
            "exposure_jumps" to jumps.size, "median_brightness" to r1(medianLuma), "washed_out_share" to r3(clippedShare),
            "eye_sectors" to eye, "floor_sectors" to floor, "ceiling_sectors" to ceiling,
            "loop_closed" to loopClosed, "loop_closed_at_s" to (if (loopClosed) r1(loopClosedAt) else -1.0),
            "path_back_at_start" to backAtStart, "path_steps" to steps, "hw_steps" to hwSteps, "path_max_distance_m" to r1(maxDistance.toDouble()),
            "doorways_marked" to doorways.size, "doorways_held" to doorways.count { it.done },
            "low_pass_share" to (if (hasBarometer) r3(lowTime / d) else -1.0),
            "height_source" to (if (hasBarometer) "barometer" else "estimated from accelerometer (bobbing only)"),
            "dropped_frames" to dropped, "max_thermal_status" to maxThermal, "lock_events" to lockEvents.size,
        )
        // Separate the worst single frame from the duration of a problem. Neither is a preview prediction.
        if (clips.isNotEmpty()) {
            numbers["peak_white_pct"] = r3(100.0 * clips.max())
            numbers["dim_frames_pct"] = r1(100.0 * lumas.count { it < R.DARK_LUMA } / lumas.size)
        }
        val clear = if (totalTime > 0) clearTime / totalTime else 0.0
        return Assessment(verdict, (100 * clear).roundToInt(), duration, findings.sortedByDescending { it.refilm }, checklist(), numbers)
    }

    /** Blurred stretches with the pipeline's centred window: below BLUR_REL of the +-5 s median for over BLUR_MIN_S. */
    private fun centredBlurStretches(): List<Pair<Double, Double>> {
        val r = Runs(0.3)
        var lo = 0
        var hi = 0
        for (i in 0 until count) {
            val t = allT[i]
            while (allT[lo] < t - R.SHARP_WINDOW_S) lo++
            while (hi < count && allT[hi] <= t + R.SHARP_WINDOW_S) hi++
            r.feed(t, t > 1.0 && allSharp[i] < R.BLUR_REL * median(allSharp, lo, hi))
        }
        return r.result(R.BLUR_MIN_S)
    }

    // ================================================================ helpers

    private fun sectorOf(yaw: Float): Int {
        val a = ((yaw % 360f) + 360f) % 360f
        return min(R.SECTORS - 1, (a / (360f / R.SECTORS)).toInt())
    }

    private fun bandOf(pitch: Float): Int = when {
        pitch < R.FLOOR_PITCH -> -1
        pitch < R.EYE_PITCH_LOW -> R.BAND_FLOOR
        pitch <= R.EYE_PITCH_HIGH -> R.BAND_EYE
        pitch <= R.CEILING_PITCH -> R.BAND_CEILING
        else -> -1
    }

    private fun median(a: DoubleArray, from: Int, to: Int): Double {
        if (to <= from) return 0.0
        val c = a.copyOfRange(from, to)
        c.sort()
        return c[c.size / 2]
    }

    private fun std(v: List<Double>): Double {
        val mean = v.average()
        return sqrt(v.sumOf { (it - mean) * (it - mean) } / v.size)
    }

    private fun times(list: List<Pair<Double, Double>>) =
        list.take(4).joinToString { if (clock(it.first) == clock(it.second)) clock(it.first) else "${clock(it.first)}–${clock(it.second)}" } +
            if (list.size > 4) "  +${list.size - 4} more" else ""

    companion object {
        const val CLOSE_PASS = WalkGuide.CLOSE
    }

    private fun log2(x: Double) = ln(x) / ln(2.0)
    private fun r1(x: Double) = (x * 10).roundToInt() / 10.0
    private fun r3(x: Double) = (x * 1000).roundToInt() / 1000.0
}
