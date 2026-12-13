package com.rpk.nammacapture.quality

import android.content.Context
import android.os.Build
import android.util.AtomicFile
import com.rpk.nammacapture.camera.CameraInfo
import com.rpk.nammacapture.settings.CaptureSpec
import com.rpk.nammacapture.camera.LockInfo
import com.rpk.nammacapture.camera.VideoFileSink
import com.rpk.nammacapture.storage.SharedFiles
import org.json.JSONArray
import org.json.JSONObject
import java.io.File
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale

/**
 * Writes <clip>_capture_report.json into Download/NammaCapture/<clip>/ and keeps Download/NammaCapture/capture_log.csv
 * (one row per clip, as the capture SOP asks). Local files only.
 */
object ReportWriter {
    fun reportName(clip: String) = "${clip}_capture_report.json"

    fun write(
        context: Context, clip: String, startedAtMs: Long, files: List<VideoFileSink.SavedFile>, assessment: Assessment,
        spec: CaptureSpec, camera: CameraInfo?, lock: LockInfo?, light: LightRecord, timelineName: String?, timelineRows: Int,
    ): String {
        val folder = SharedFiles.folder(clip)
        val json = JSONObject().apply {
            put("clip", clip)
            put("recorded_at", iso(startedAtMs))
            put("app", "Namma Capture")
            put("app_version", context.packageManager.getPackageInfo(context.packageName, 0).versionName ?: "")
            put("device", "${Build.MANUFACTURER} ${Build.MODEL}")
            put("android", Build.VERSION.RELEASE)
            put("verdict", assessment.verdict.name.lowercase())
            put("verdict_text", assessment.verdict.title)
            put("score", assessment.score)
            put("duration_s", assessment.durationSec)
            put("folder", folder)
            put("timeline", timelineName ?: JSONObject.NULL)
            put("timeline_rows", timelineRows)
            put("light_check", JSONObject().apply {
                light.fields.forEach { (key, value) -> put(key, value ?: JSONObject.NULL) }
            })
            put("files", JSONArray().apply {
                files.forEach { put(JSONObject().put("name", it.name).put("bytes", it.bytes).put("folder", it.folder)) }
            })
            put("video", JSONObject().apply {
                put("width", spec.width); put("height", spec.height); put("fps", spec.fps)
                put("codec", spec.codec.label); put("bitrate", spec.bitrate); put("dynamic_range", "SDR")
                put("max_file_bytes", spec.maxFileBytes)
            })
            camera?.let { c ->
                put("camera", JSONObject().apply {
                    put("label", c.label); put("camera_id", c.cameraId); put("physical_id", c.physicalId ?: JSONObject.NULL)
                    put("lens_pin", c.pin.name.lowercase())
                    put("equivalent_focal_mm", c.equivFocalMm.toDouble()); put("hfov_deg", c.hfovDeg.toDouble())
                    put("hardware_level", c.hardwareLevel); put("ois", c.ois); put("electronic_stabilization", "off")
                    put("fps_range", c.fpsRange); put("orientation_hint", c.orientationHint)
                    put("torch", "off"); put("digital_zoom", "off"); put("scene_mode", "off")
                })
            }
            lock?.let { l ->
                put("locks", JSONObject().apply {
                    l.controls.forEach { ctl ->
                        put(ctl.key, JSONObject().put("state", ctl.state.name.lowercase()).put("value", ctl.value)
                            .put("note", ctl.note ?: JSONObject.NULL))
                    }
                    put("exposure_ns", l.exposureNs); put("iso", l.iso); put("manual_exposure", l.manualExposure)
                    put("focus_diopters", l.focusDiopters?.toDouble() ?: JSONObject.NULL)
                    put("underexposed", l.underexposed); put("light_flicker", l.flicker ?: JSONObject.NULL)
                    put("light_flicker_source", if (l.flicker == null) "steady light" else if (l.flickerDetected) "camera" else "local default")
                    l.room?.let { x ->
                        put("room_light", JSONObject().put("directions_seen", x.directions).put("stops_down_for_highlights", r2(x.stopsDown))
                            .put("expected_brightness", r2(x.expectedLuma)).put("stops_still_over", r2(x.stopsOver)))
                    }
                    put("light_setting", JSONObject().apply {
                        put("mode", l.plan.mode.name.lowercase())
                        if (l.plan.mode == com.rpk.nammacapture.settings.LightMode.MANUAL) {
                            put("manual_shutter", l.plan.shutter.label); put("manual_iso", l.plan.iso)
                        }
                    })
                })
                put("camera_refusals", JSONArray().apply { l.notes.forEach { put(it) } })
            }
            put("checklist", JSONArray().apply {
                assessment.checklist.forEach { put(JSONObject().put("item", it.title).put("done", it.done).put("detail", it.detail)) }
            })
            put("findings", JSONArray().apply {
                assessment.findings.forEach { f ->
                    put(JSONObject().apply {
                        put("severity", if (f.refilm) "re-film" else "weak")
                        put("title", f.title); put("detail", f.detail); put("fix", f.fix)
                        put("times", JSONArray().apply { f.times.forEach { put(JSONArray().put(it.first).put(it.second)) } })
                    })
                }
            })
            put("numbers", JSONObject(assessment.numbers))
        }
        SharedFiles.writeText(context, folder, reportName(clip), "application/json", json.toString(1))
        appendLog(context, clip, startedAtMs, files, assessment, light)
        return folder
    }

    private fun appendLog(context: Context, clip: String, startedAtMs: Long, files: List<VideoFileSink.SavedFile>,
                          a: Assessment, light: LightRecord) {
        val local = AtomicFile(File(context.filesDir, "capture_log.csv"))
        val previous = if (local.baseFile.exists()) local.openRead().bufferedReader().use { it.readText() } else ""
        val csv = light.appendToLog(previous, listOf(
            clip, files.joinToString(" ") { it.name }, iso(startedAtMs), "%.1f".format(Locale.US, a.durationSec),
            a.verdict.name.lowercase(), a.score.toString(), "${Build.MANUFACTURER} ${Build.MODEL}",
            a.findings.joinToString("; ") { it.title },
        ))
        val out = local.startWrite()
        try {
            out.write(csv.toByteArray())
            local.finishWrite(out)
        } catch (e: Exception) {
            local.failWrite(out)
            throw e
        }
        SharedFiles.writeText(context, SharedFiles.folder(), "capture_log.csv", "text/csv", csv)
    }

    private fun r2(x: Double) = Math.round(x * 100) / 100.0
    private fun iso(ms: Long) = SimpleDateFormat("yyyy-MM-dd'T'HH:mm:ssXXX", Locale.US).format(Date(ms))
}
