package com.rpk.nammacapture.quality

import com.rpk.nammacapture.analysis.Brief
import com.rpk.nammacapture.analysis.FrameMetrics
import com.rpk.nammacapture.settings.Rules as R

/**
 * A clear frame on the far side of a gap can look fine while sharing nothing with the near side.
 * Keep one recent, trackable view in memory. Only compute descriptors if tracking actually fails.
 * Called under QualityMonitor's lock. The analyzer allocates a fresh small image for each frame.
 */
internal class ViewRecovery {
    private var lastClear: FrameMetrics? = null
    private var clearAt = 0.0
    private var lostSince = Double.NaN
    private var reference: Brief.Descriptors? = null
    private var expires = 0.0
    private var lastCheck = Double.NEGATIVE_INFINITY
    private var matchedAt = Double.NEGATIVE_INFINITY
    private var hits = 0

    val target get() = if (reference != null) lastClear else null
    fun matched(t: Double) = t - matchedAt < 2.5

    fun clear() {
        lastClear = null
        lostSince = Double.NaN
        reference = null
        lastCheck = Double.NEGATIVE_INFINITY
        matchedAt = Double.NEGATIVE_INFINITY
        hits = 0
    }

    fun observe(m: FrameMetrics, t: Double, good: Boolean, trackingLost: Boolean) {
        if (reference != null && t >= expires) clear()
        val ref = reference
        val clearView = good && m.trackedShare >= R.MIN_OVERLAP && m.luma >= R.VERY_DARK_LUMA &&
            m.keypoints.size >= 2 * R.LOOP_MATCHES
        if (ref == null) {
            if (clearView) {
                lastClear = m
                clearAt = t
            }
            if (!trackingLost) {
                lostSince = Double.NaN
                return
            }
            val previous = lastClear ?: return
            if (lostSince.isNaN()) lostSince = t
            if (t - lostSince < R.RECOVERY_LOSS_S) return
            // An old viewpoint from an earlier turn could send the walker to the wrong place.
            if (lostSince - clearAt > R.FRAME_GAP_S) return clear()
            val described = describe(previous)
            if (described.count < R.LOOP_MATCHES) return clear()
            reference = described
            expires = t + R.RECOVERY_SHOW_S
            matchedAt = Double.NEGATIVE_INFINITY
            return
        }
        // The first frame back often has *poor* overlap with the unrelated
        // frames just seen. Compare with the saved view, independently of flow.
        if (m.luma < R.VERY_DARK_LUMA || m.keypoints.size < 2 * R.LOOP_MATCHES) {
            hits = 0
            return
        }
        if (t - lastCheck < R.RECOVERY_CHECK_S) return
        lastCheck = t
        hits = if (Brief.match(ref, describe(m)) >= R.LOOP_MATCHES) hits + 1 else 0
        if (hits >= 2) {
            clear()
            matchedAt = t
        }
    }

    private fun describe(m: FrameMetrics) = Brief.describe(m.small, m.smallWidth, m.smallHeight, m.keypoints)
}
