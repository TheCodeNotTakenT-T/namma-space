package com.rpk.nammacapture.settings

/*
 * EVERY NUMBER THE APP USES, IN ONE PLACE.
 *
 * CaptureSpec: what is recorded and how the camera is locked.
 * Rules:       what is measured while filming, when a warning shows, and what the end-of-take verdict needs.
 *
 * Change a value, rebuild, and the whole app follows. The pipeline these protect (namma-space) keeps sharp frames,
 * at least 2 per second and one whenever the image moves 7% of its width; COLMAP must match each frame with its
 * neighbours; the monocular depth model scales the scene; the walk is built under the path at the median phone height.
 */

enum class VideoCodec(val label: String) { H264("H.264"), HEVC("HEVC") }

/**
 * Recording size, chosen before a take. 1080p is the default: smaller files, a cooler phone, and every part of the app
 * tuned on it. 4K gives the model finer detail (the pipeline trains on frames up to 2880 px long) at ~2.4x the file size.
 */
enum class Resolution(val label: String, val width: Int, val height: Int, val bitrate: Int, val blurb: String) {
    FHD("1080p", 1920, 1080, 25_000_000, "Recommended. Smaller files, phone stays cooler."),
    UHD("4K", 3840, 2160, 60_000_000, "Finer detail in the model. Files ~2.4× bigger; the phone runs warmer."),
}

/**
 * How the exposure is chosen when the camera locks. Every shutter offered is a whole number of mains-flicker periods
 * (1/100 s and 1/50 s at 50 Hz, 1/120 s and 1/60 s at 60 Hz), or 1/250 s for daylight: any other shutter makes the
 * frames pulse and band under room lights. The setting is fixed once recording starts.
 */
enum class LightMode(val label: String, val blurb: String, val maxPeriods: Int, val maxIso: Int) {
    NORMAL("Normal", "Recommended. Sharpest frames: 1/100 s, ISO up to 3200.", 1, 3200),
    DIM("Dim room", "Up to 1/50 s when needed: about 40% brighter. Turn twice as slowly.", 2, 3200),
    VERY_DIM("Very dim", "Up to 1/50 s and ISO 6400: brightest, but grainy. Turn twice as slowly.", 2, 6400),
    MANUAL("Manual", "Choose the shutter and ISO yourself.", 0, 0),
}

/** Manual shutter choices: flicker periods (1 = 1/100 s at 50 Hz), or 0 for 1/250 s in steady daylight. */
enum class ManualShutter(val label: String, val periods: Int, val note: String) {
    DAYLIGHT("1/250", 0, "daylight only: bands under room lights"),
    ONE("1/100", 1, "recommended"),
    TWO("1/50", 2, "brighter, turn slowly"),
}

val MANUAL_ISOS = listOf(400, 800, 1600, 3200, 6400)

/** The exposure choice for the next take. */
data class ExposurePlan(
    val mode: LightMode = LightMode.NORMAL,
    val shutter: ManualShutter = ManualShutter.ONE,
    val iso: Int = 1600,
) {
    val label: String get() = if (mode == LightMode.MANUAL) "${shutter.label} · ISO $iso" else mode.label
    /** A darker take is the walker's informed choice in these modes: dimness is then not a reason to re-film. */
    val dimChosen: Boolean get() = mode != LightMode.NORMAL
}

data class CaptureSpec(
    // ---------------------------------------------------------------- recording
    val width: Int = 1920,
    val height: Int = 1080,
    val fps: Int = 30,
    /** Well above the 20 Mbps floor: keyframes come straight out of this stream, so compression artefacts become texture. */
    val bitrate: Int = 25_000_000,
    val codec: VideoCodec = VideoCodec.H264,
    /** Each file rolls over seamlessly to the next part here: the pipeline refuses any video of 4 GB (4e9 bytes) or more. */
    val maxFileBytes: Long = 3_800_000_000L,
    /** A "file nearly full" note shows above this size (the recording then continues into the next part by itself). */
    val warnFileBytes: Long = 3_500_000_000L,
    /** Recording does not start with less free storage than this. */
    val minFreeBytes: Long = 5_000_000_000L,

    // ---------------------------------------------------------------- exposure, white balance, focus
    /** Auto exposure and white balance meter a representative view this long before they are locked ... */
    val meterMs: Long = 2_000L,
    /** ... waiting at most this long for them to settle. */
    val meterMaxMs: Long = 3_500L,
    /** Shutter aimed for in steady light (daylight, flicker-free lamps) when the ISO allows it. */
    val preferredExposureNs: Long = 4_000_000L,  // 1/250 s
    /**
     * Longest shutter ever used with manual exposure: 1/100 s. Under mains lighting the shutter is a whole number of
     * flicker periods (light pulses at twice the mains frequency): 1/100 s at 50 Hz, 1/120 s at 60 Hz. Any other
     * shutter makes frames pulse in brightness and puts rolling bands across them (the test takes of 11 Dec ran
     * 1/120 s under 50 Hz tube lights).
     */
    val maxExposureNs: Long = 10_000_000L,       // 1/100 s
    /** Mains frequency assumed when the camera cannot tell (India: 50 Hz). */
    val defaultMainsHz: Int = 50,
    /** [defaultMainsHz] comes from the phone's country: it then wins over the camera's flicker statistics. */
    val mainsKnown: Boolean = false,
    /**
     * ISO ceiling. The 11 Dec takes at ISO 1600 had a median brightness of 23/255 (R04): noise from a higher ISO is
     * gentler on feature matching than footage that dark, which compression then flattens.
     */
    val maxIso: Int = 3200,
    /** Focus is locked here (metres) ... */
    val focusMetres: Float = 2.5f,
    /** ... or at the lens's hyperfocal distance when that lies between these (metres) ... */
    val hyperfocalMinM: Float = 1.5f,
    val hyperfocalMaxM: Float = 4.0f,
    /**
     * ... and never nearer than this when the lens has no distance scale and focus is held where autofocus settled
     * (R05 locked at 0.94 m: everything past ~1.5 m was soft).
     */
    val nearestFocusM: Float = 2.2f,

    // ---------------------------------------------------------------- lens and image processing
    /** Main 1x lens only: 35 mm-equivalent focal length window (below: ultra-wide, above: tele). */
    val mainLensMinMm: Float = 19f,
    val mainLensMaxMm: Float = 36f,
    val mainLensTargetMm: Float = 26f,
    /** Optical stabilisation moves the lens slightly but does not warp frames; electronic stabilisation is always off. */
    val keepOis: Boolean = true,
    /** Lens distortion correction off, so every frame has the same raw lens model COLMAP fits (OPENCV). */
    val distortionCorrectionOff: Boolean = true,
) {
    val frameDurationNs: Long get() = 1_000_000_000L / fps
    val bytesPerSecond: Long get() = bitrate / 8L
    val summary: String get() = "${height}p$fps · ${codec.label} · ${bitrate / 1_000_000} Mbps"
    /** Flicker period at the default mains frequency (10 ms at 50 Hz). */
    val defaultPeriodNs: Long get() = 1_000_000_000L / (2L * defaultMainsHz)
    val resolution: Resolution get() = if (width >= 3840) Resolution.UHD else Resolution.FHD

    fun with(r: Resolution) = copy(width = r.width, height = r.height, bitrate = r.bitrate)
}

object Rules {
    // ---------------------------------------------------------------- live analysis
    /** Width of the grayscale analysis stream that runs beside the recording (the camera's nearest size in this range). */
    const val ANALYSIS_MIN_WIDTH = 320
    const val ANALYSIS_MAX_WIDTH = 480
    /** Frames analysed per second: at most this (spares the CPU so the recording never drops frames) ... */
    const val ANALYSIS_MAX_HZ = 15.0
    /** ... and at least this, or the report says the phone could not keep up. */
    const val ANALYSIS_MIN_HZ = 10.0
    /** Corners and optical flow run on a copy this wide (as in the pipeline's capture check). */
    const val FLOW_WIDTH = 320

    // ---------------------------------------------------------------- turning speed (gyroscope, degrees per second)
    /** Below this the phone is steady. */
    const val STEADY_TURN = 12.0
    /**
     * The target turning speed follows the shutter: the speed at which a turn smears MOTION_BLUR_PX during one
     * exposure (8.7°/s at 1/100 s on a 72° lens, a quarter turn in ~10 s), kept within these bounds. The 11 Dec takes
     * showed sharpness falling from 0.83 of the local best below 4°/s to 0.63 at 8-12°/s and 0.57 at 12-18°/s at 1/120 s.
     */
    const val TARGET_TURN_MIN = 4.0     // 1/50 s (Light: Dim room) gives 4.4°/s: a quarter turn in ~20 s
    const val TARGET_TURN_MAX = 20.0
    /** Before the shutter is known (and in tests): the target at 1/100 s. */
    const val TARGET_TURN = 9.0
    /** Red, "turning too fast": this many times the target, within FAST_TURN_MIN..FAST_TURN_MAX. */
    const val FAST_TURN_FACTOR = 2.2
    const val FAST_TURN_MIN = 10.0
    const val FAST_TURN_MAX = 35.0
    const val FAST_TURN = 20.0

    // ---------------------------------------------------------------- sharpness
    /** Variance of the Laplacian is compared with its own rolling median over +-this many seconds ... */
    const val SHARP_WINDOW_S = 5.0
    /** ... and below this share of that median ... */
    const val BLUR_REL = 0.6
    /** ... for longer than this is a blurred stretch. */
    const val BLUR_MIN_S = 0.5
    /** Predicted motion blur = angular rate x exposure time x focal length in pixels at 1080p; warn above this. */
    const val MOTION_BLUR_PX = 2.0

    // ---------------------------------------------------------------- detail and overlap
    /** Trackable corners in the 320-wide frame: fewer means a plain wall or floor fills the view. */
    const val LOW_DETAIL = 25
    /** Shi-Tomasi corner settings (OpenCV-like) and an absolute floor so sensor noise on a plain wall is not "detail". */
    const val CORNER_QUALITY = 0.01f
    const val CORNER_MIN_DISTANCE = 7
    const val CORNER_MIN_RESPONSE = 800f
    /** Share of corners still tracked from the previous analysed frame. */
    const val MIN_OVERLAP = 0.5
    /** No frame the pipeline could use for this long leaves a hole in the frame sequence. */
    const val FRAME_GAP_S = 1.0
    /** A sustained loss of trackable points offers a chance to return to the last clear view. */
    const val RECOVERY_LOSS_S = 1.5
    const val RECOVERY_SHOW_S = 15.0
    const val RECOVERY_CHECK_S = 0.2

    // ---------------------------------------------------------------- brightness
    /** Median brightness (0-255) below which the footage is too dark ... */
    const val DARK_LUMA = 55.0
    /** ... and below which it is too dark to build well: a re-film with the lights on (R04: 23). */
    const val VERY_DARK_LUMA = 30.0
    /** "Too dark" takes the coaching line only this long into a take; after that it is a small badge. */
    const val DARK_COACH_S = 8.0
    /** Share of pure-white pixels above which a window or sunlight is blowing out the frame. */
    const val CLIPPED = 0.05
    /** A brightness change of this many stops within [EXPOSURE_WINDOW_S] while turning slower than STEADY_TURN is a jump. */
    const val EXPOSURE_STOPS = 0.5
    const val EXPOSURE_WINDOW_S = 0.5
    /** The (single) brightness-jump warning stays up this long. */
    const val EXPOSURE_WARN_S = 4.0

    /** Share of the take with more than CLIPPED_PART pure white before the verdict says so (R09: 24%, and nothing said). */
    const val CLIPPED_PART = 0.03
    const val CLIPPED_TAKE_SHARE = 0.10

    // ---------------------------------------------------------------- the room light check (before the locks)
    /** Directions (of SECTORS) to see before the exposure is chosen for the room: with a 70° view, 9 show all of it. */
    const val LIGHT_CHECK_DIRECTIONS = 9
    /** Turning faster than this, auto exposure lags too far behind what the frame shows (degrees per second). */
    const val LIGHT_CHECK_MAX_TURN = 60.0
    const val LIGHT_CHECK_FAST_TURN = 40.0
    /** After the turn, metering waits until the phone is held on the starting view this long (s), but not longer than: */
    const val LIGHT_CHECK_STEADY_S = 0.8
    const val LIGHT_CHECK_AIM_MAX_S = 8.0
    /** Mean brightness (0-255) the room is exposed for when nothing in it clips ... */
    const val ROOM_LUMA = 90.0
    /** ... how far that may drop to keep windows and lamps from clipping (about one stop) ... */
    const val ROOM_LUMA_MIN = 66.0
    /** ... and the least the darkest direction may get. */
    const val DARKEST_LUMA_MIN = 40.0
    /** The brightest share of a view that may not clip, and how far a view that already clips is assumed to be over. */
    const val HIGHLIGHT_SHARE = 0.015
    const val CLIPPED_STOPS = 0.7

    // ---------------------------------------------------------------- moving things (people, ceiling fans)
    /** Checked only while the phone is nearly still (gyro and image both): then anything that changes is moving. */
    const val MOVING_MAX_TURN = 8.0
    const val MOVING_MAX_FLOW_PX = 1.0
    /** The 320-wide frame is split into blocks this many pixels across ... */
    const val MOVING_BLOCK_PX = 10
    /** ... a block whose mean difference from the last frame exceeds the frame's typical difference by this is moving ... */
    const val MOVING_BLOCK_DIFF = 12.0
    /** ... and beyond this many times its own texture (mean gradient) plus this floor: not leftover camera motion ... */
    const val MOVING_TEXTURE_FACTOR = 1.5
    const val MOVING_TEXTURE_FLOOR = 4.0
    /** ... and this many moving blocks (but under MOVING_MAX_SHARE of the frame, which is a lighting change) ... */
    const val MOVING_MIN_BLOCKS = 4
    const val MOVING_MAX_SHARE = 0.6
    /** ... for this long means something is moving in view. */
    const val MOVING_MIN_S = 0.6

    // ---------------------------------------------------------------- holding the phone
    /** Hand jitter around the smooth turn (gyro, degrees per second RMS). */
    const val SHAKE = 14.0     // at 1/100 s. 11 Dec: sharpness fell to ~0.6 of the local best at 12-18°/s of jitter
    /** Jitter smears in proportion to the shutter: the limit scales as SHAKE x (1/100 s / shutter), within these. R01 at
     *  1/60 s: 0.47 of the local best already at 8-12°/s of jitter. */
    const val SHAKE_MIN = 6.0
    const val SHAKE_MAX = 18.0
    const val SHAKE_REF_EXPOSURE_NS = 10_000_000L
    /** Roll away from level (degrees) for longer than TILT_MIN_S. */
    const val TILT = 12.0
    const val TILT_MIN_S = 2.0
    /** Roll beyond this is the phone held upright (portrait). */
    const val SIDEWAYS = 60.0
    /** Pointing straight up at the ceiling or down at the floor (pitch, degrees) for longer than STRAIGHT_MIN_S. */
    const val STRAIGHT_PITCH = 60.0
    const val STRAIGHT_MIN_S = 3.0

    // ---------------------------------------------------------------- phone height (barometer, after "Calibrate" at eye level)
    /** Below eye level by more than this (metres) is a low pass ... */
    const val LOW_HEIGHT_M = -0.35
    /** ... which is fine if short: warn after this many seconds in a row ... */
    const val LOW_MAX_S = 20.0
    /** ... or when low passes pass this share of the take. */
    const val LOW_SHARE_LIMIT = 0.45
    /** Height wandering more than this (metres, standard deviation over HEIGHT_WINDOW_S) is "up and down a lot". */
    const val HEIGHT_BOB_M = 0.25
    const val HEIGHT_WINDOW_S = 10.0
    /** Vertical bounce of the phone while walking (m/s^2 RMS over 2 s) above this. */
    const val BOUNCE_MS2 = 2.5
    /**
     * No barometer: the vertical movement is estimated from the accelerometer (twice integrated, with these leak times so
     * it does not drift). It only sees up-and-down movement over a few seconds, not slow height changes, so low passes
     * are not checked; the phone moving up and down by more than this (metres, standard deviation over
     * HEIGHT_EST_WINDOW_S) is warned.
     */
    const val HEIGHT_EST_BOB_M = 0.10
    const val HEIGHT_EST_WINDOW_S = 4.0
    const val HEIGHT_EST_VELOCITY_LEAK_S = 1.0
    const val HEIGHT_EST_POSITION_LEAK_S = 3.0

    // ---------------------------------------------------------------- rough path (step counting + heading)
    /**
     * A step is a vertical acceleration peak above max(STEP_PEAK_MS2, STEP_PEAK_RMS x the recent RMS), followed by a dip.
     * Walking slowly with the phone held out in both hands gives small peaks: the 1.2 m/s^2 used before counted 0 steps
     * in the 6.7-minute R04 walk (vertical RMS 0.16 m/s^2). Peaks only count once STEP_RHYTHM of them come at a walking
     * rhythm (STEP_MIN_INTERVAL_S..STEP_MAX_INTERVAL_S apart), so hand jitter while standing is not walking.
     */
    const val STEP_PEAK_MS2 = 0.35
    const val STEP_PEAK_RMS = 1.0      // x the RMS of the smoothed signal: a sine-like step peaks at 1.41x
    const val STEP_MIN_INTERVAL_S = 0.35
    const val STEP_MAX_INTERVAL_S = 1.6
    const val STEP_RHYTHM = 3
    const val STEP_LENGTH_M = 0.65
    /** Once the path is this far from the start, coming back within BACK_AT_START_M is "back at the start". */
    const val LEFT_START_M = 3.0
    const val BACK_AT_START_M = 1.5

    // ---------------------------------------------------------------- coverage: 12 compass directions x 3 tilt bands
    const val SECTORS = 12
    const val BAND_FLOOR = 0            // pitch FLOOR_PITCH..EYE_PITCH_LOW: the floor at a slant
    const val BAND_EYE = 1              // pitch EYE_PITCH_LOW..EYE_PITCH_HIGH: the main pass
    const val BAND_CEILING = 2          // pitch EYE_PITCH_HIGH..CEILING_PITCH: the wall-ceiling line
    const val FLOOR_PITCH = -55f
    const val EYE_PITCH_LOW = -15f
    const val EYE_PITCH_HIGH = 15f
    const val CEILING_PITCH = 55f
    /** Seconds of good footage in a cell before it counts as filmed. */
    const val CELL_SECONDS = 0.4
    const val EYE_SECTORS_NEEDED = 10
    const val SLANT_SECTORS_NEEDED = 6
    /** Pointing below eye level this long while eye level is unfinished: "Lift the phone to eye level". */
    const val LOW_PITCH_NUDGE_S = 6.0
    /** After this many seconds with fewer steps than WALK_HINT_STEPS but a full turn: "Take a few steps". */
    const val WALK_HINT_AFTER_S = 60.0
    const val WALK_HINT_STEPS = 8
    /** Once the room is covered: this long for a closer pass along doors, windows and furniture. */
    const val CLOSE_PASS_S = 40.0
    /** "Not filmed yet" hints start after this many seconds. */
    const val DIRECTIONS_HINT_AFTER_S = 30.0

    // ---------------------------------------------------------------- loop closure and doorways
    /** BRIEF matches with the starting view that mean "back at the start" (twice in a row). */
    const val LOOP_MATCHES = 25
    /** Fewer than this after the first seconds: the walk has left the start. */
    const val LOOP_AWAY_MATCHES = 10
    const val DOORWAY_HOLD_S = 2.5
    /** A slow look from one room into the next is fine at this turning speed. */
    const val DOORWAY_STEADY = 15.0
    const val DOORWAY_WINDOW_S = 10.0
    /** Without a doorway marked for this long, a reminder to pause at doors shows for REMINDER_SHOW_S. */
    const val DOOR_REMINDER_S = 90.0
    const val REMINDER_SHOW_S = 6.0

    // ---------------------------------------------------------------- the phone itself
    /** Dropped-frame warning stays up this long after frames were dropped. */
    const val DROPPED_WARN_S = 2.0
    /** A lens, exposure, white balance or focus change the app did not ask for: the big red warning stays this long. */
    const val ALARM_SHOW_S = 5.0
    /** A focal length change of this many mm in the capture results means the phone switched lenses. */
    const val FOCAL_CHANGE_MM = 0.05f

    // ---------------------------------------------------------------- the verdict
    const val REFILM_BLUR = 0.15        // share of the take (capture_check.py)
    const val REFILM_FAST = 0.15
    const val REFILM_LOW_DETAIL = 0.30
    const val REFILM_JUMPS = 3
    const val REFILM_USABLE = 0.60      // below this share of usable footage the camera solve drops too many frames
    const val REFILM_GAPS = 0.15
    const val REFILM_OVERLAP = 0.25
    const val MIN_SECONDS = 10.0
    const val SHORT_SECONDS = 20.0
    /** The timeline CSV is flushed to storage at least this often (seconds). */
    const val TIMELINE_FLUSH_S = 2.0
    /** Debounce: a warning shows once its condition held for most (this share) of its window. */
    const val ISSUE_MAJORITY = 0.6
}
