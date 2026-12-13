package com.rpk.nammacapture.quality

import com.rpk.nammacapture.analysis.FrameMetrics
import com.rpk.nammacapture.settings.Rules
import kotlin.math.abs

/** Keep the words, thresholds and order in sync with namma.capture_check and CAPTURE_SOP. */
object WalkGuide {
    const val EYE = "Eye-level loop"
    const val FLOOR = "Floor at a slant"
    const val HIGH = "Wall–ceiling line"
    const val CLOSE = "Closer pass"
    const val SIDE = "Side views"
    const val BACK = "Back to the start"
    const val LIGHT = "Bright window, dark detail"
    const val SETUP = "Shade the window. Light the dark side."
    const val EDGE = "Keep the window at the edge."
    const val ACROSS = "Keep the detail centred. Take two slow steps across."
    const val PASS = "Pass doors and furniture slowly, about 1.5 m away."
    const val SEEN = "Side motion seen"
    const val MISSED = "Side motion unclear"
    const val GLARE = "Washed-out highlights"
    const val SIDE_SUFFIX = "_SideViews"

    fun clipName(base: String, side: Boolean): String {
        val clean = base.replace(SIDE_SUFFIX, "").ifBlank { "Room" }
        return if (side) clean.take(60 - SIDE_SUFFIX.length) + SIDE_SUFFIX else clean
    }
}

/** A cue for horizontal parallax, not a pose estimate. Near and far features should
 * separate horizontally. Pure pans shift them together. A blank plane may give no cue. */
class SideMotion(private val horizontalOnly: Boolean = true) {
    private data class Sample(val t: Double, val duration: Double, val pixels: Double)
    private val recent = ArrayDeque<Sample>()
    var seenAt = -1.0
        private set

    fun add(t: Double, m: FrameMetrics) {
        if (seenAt >= 0) return
        while (recent.isNotEmpty() && recent.first().t < t - 6.0) recent.removeFirst()
        if (m.dtSec !in 0.02..0.20 || m.corners < Rules.LOW_DETAIL || m.trackedShare < Rules.MIN_OVERLAP ||
            m.clippedShare > Rules.CLIPPED_PART || m.luma < Rules.DARK_LUMA || !m.flowFrac.isFinite() ||
            m.flowFrac * 70 / m.dtSec > Rules.FAST_TURN) return
        val spread = if (horizontalOnly) m.spreadX else maxOf(m.spreadX, m.spreadY)
        val shift = if (horizontalOnly) abs(m.shiftX) else m.flowPx
        if (horizontalOnly && spread < 1.35 * m.spreadY) return
        if (spread < maxOf(.45, .4 * shift)) return
        recent.addLast(Sample(t, m.dtSec, spread.coerceAtMost(3.0)))
        if (recent.sumOf { it.duration } >= 1.5 && recent.sumOf { it.pixels } >= 20) seenAt = t
    }
}
