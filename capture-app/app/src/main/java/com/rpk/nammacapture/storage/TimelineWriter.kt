package com.rpk.nammacapture.storage

import android.content.Context
import android.net.Uri
import com.rpk.nammacapture.quality.TimelineRow
import com.rpk.nammacapture.settings.Rules
import java.io.BufferedWriter
import java.io.OutputStreamWriter
import java.util.Locale

/**
 * <clip>_timeline.csv next to the video: one row per analysed frame (10-15 a second) with every live number, the
 * warnings that were on, and the camera's exposure, ISO and focus, so a take can be read second by second. The time
 * column is seconds into the video. Written as the take is filmed; a crash leaves the rows written so far.
 */
class TimelineWriter(private val context: Context, folder: String, clip: String) {
    val name = "${clip}_timeline.csv"
    val uri: Uri = SharedFiles.create(context, folder, name, "text/csv")
    private val out: BufferedWriter = BufferedWriter(OutputStreamWriter(context.contentResolver.openOutputStream(uri, "w")!!), 1 shl 16)
    private var lastFlush = 0.0
    var rows = 0
        private set

    init {
        out.write(HEADER)
        out.newLine()
    }

    @Synchronized
    fun write(r: TimelineRow, part: Int) {
        val f = { v: Double, d: Int -> if (v.isNaN()) "" else String.format(Locale.US, "%.${d}f", v) }
        out.write(listOf(
            f(r.t, 3), part.toString(), f(r.sharpness, 1), f(r.sharpRel, 3), r.corners.toString(), f(r.trackedShare, 3),
            f(r.flowPx, 2), f(r.turnDegS, 1), f(r.shakeDegS.toDouble(), 1), f(r.rollDeg.toDouble(), 1),
            f(r.pitchDeg.toDouble(), 1), f(r.headingDeg.toDouble(), 1), f(r.heightM.toDouble(), 3), r.heightSource,
            f(r.bounceMs2.toDouble(), 2), f(r.luma, 1), f(r.whiteShare, 4), r.movingBlocks.toString(), r.blockCount.toString(),
            f(r.blurPxPredicted, 2), r.warnings.joinToString("|") { it.name.lowercase() }, r.livePct.toString(),
            r.exposureNs.toString(), if (r.exposureNs > 0) "1/${Math.round(1e9 / r.exposureNs)}" else "", r.iso.toString(),
            f(r.focusDiopters.toDouble(), 3), if (r.focusDiopters > 0f) f(1.0 / r.focusDiopters, 2) else "",
            r.droppedFrames.toString(), f(r.analysisHz, 1), r.steps.toString(), r.hwSteps.toString(), f(r.pathX.toDouble(), 2), f(r.pathY.toDouble(), 2),
        ).joinToString(","))
        out.newLine()
        rows++
        if (r.t - lastFlush >= Rules.TIMELINE_FLUSH_S) {
            out.flush()
            lastFlush = r.t
        }
    }

    /** Closes the file and makes it visible; returns the name it was saved under. */
    @Synchronized
    fun close(): String {
        runCatching { out.close() }
        SharedFiles.publish(context, uri)
        return SharedFiles.displayName(context, uri, name)
    }

    fun discard() {
        runCatching { out.close() }
        SharedFiles.delete(context, uri)
    }

    companion object {
        const val HEADER = "video_time_s,file_part,sharpness_lapvar,sharpness_vs_last5s,corners,tracked_share,flow_px," +
            "turn_deg_s,shake_deg_s,roll_deg,pitch_deg,heading_deg,height_m,height_source,bounce_ms2,brightness," +
            "white_share,moving_blocks,blocks,predicted_blur_px,warnings,live_pct,exposure_ns,shutter,iso," +
            "focus_diopters,focus_m,dropped_frames_total,analysis_hz,steps,hw_steps,path_x_m,path_y_m"
    }
}
