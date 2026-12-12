package com.rpk.nammacapture.camera

import com.rpk.nammacapture.settings.CaptureSpec
import android.hardware.camera2.CameraCharacteristics
import android.hardware.camera2.CameraManager
import android.media.MediaRecorder
import kotlin.math.abs
import kotlin.math.atan
import kotlin.math.hypot

/** How firmly the main lens is held. */
enum class LensPin {
    /** A camera with a single lens: it cannot switch. */
    STANDALONE,
    /** The main lens's own physical id, streamed directly inside a multi-camera. */
    PHYSICAL,
    /** Only the multi-camera was usable: kept at 1x zoom and watched for lens switches. */
    LOGICAL_1X,
}

/** One way to film with the main lens. */
data class CameraChoice(
    val cameraId: String,
    val physicalId: String?,
    /** Characteristics of the lens that actually films (the physical one when [physicalId] is set). */
    val characteristics: CameraCharacteristics,
    val logicalCharacteristics: CameraCharacteristics,
    val pin: LensPin,
    val equivFocalMm: Float,
    val hfovDeg: Float,
) {
    val lensId: String get() = physicalId ?: cameraId
    val label: String get() = "Main 1× · ${equivFocalMm.toInt()} mm"
}

/**
 * Finds the main 1x wide lens and nothing else. Ultra-wide (13-16 mm equivalent) and tele (50 mm+) lenses are never
 * candidates: their distortion or narrow view hurt the reconstruction. Options are ordered from firmest pin to weakest;
 * the controller falls back down the list only when the phone refuses a configuration.
 */
object MainCameraPicker {
    private const val MAIN_EQUIV_MM = 26f   // only to pick among a lens's own focal lengths; the limits are in Settings
    private const val FULL_FRAME_DIAGONAL = 43.27f

    fun candidates(manager: CameraManager, spec: CaptureSpec): List<CameraChoice> {
        val found = mutableListOf<CameraChoice>()
        for (id in manager.cameraIdList) {
            val ch = runCatching { manager.getCameraCharacteristics(id) }.getOrNull() ?: continue
            if (ch.get(CameraCharacteristics.LENS_FACING) != CameraCharacteristics.LENS_FACING_BACK) continue
            val caps = ch.get(CameraCharacteristics.REQUEST_AVAILABLE_CAPABILITIES) ?: IntArray(0)
            val logical = caps.contains(CameraCharacteristics.REQUEST_AVAILABLE_CAPABILITIES_LOGICAL_MULTI_CAMERA)
            if (logical) {
                for (pid in ch.physicalCameraIds) {
                    val pch = runCatching { manager.getCameraCharacteristics(pid) }.getOrNull() ?: continue
                    if (!recordsVideo(pch, spec)) continue
                    optics(pch)?.let { (f, h) -> found += CameraChoice(id, pid, pch, ch, LensPin.PHYSICAL, f, h) }
                }
            }
            if (recordsVideo(ch, spec)) optics(ch)?.let { (f, h) ->
                found += CameraChoice(id, null, ch, ch, if (logical) LensPin.LOGICAL_1X else LensPin.STANDALONE, f, h)
            }
        }
        return found
            .filter { it.equivFocalMm in spec.mainLensMinMm..spec.mainLensMaxMm }
            .distinctBy { it.cameraId to it.physicalId }
            .sortedWith(compareBy<CameraChoice>({ it.pin.ordinal }, { abs(it.equivFocalMm - spec.mainLensTargetMm) }, { it.cameraId }))
    }

    fun recordsVideo(ch: CameraCharacteristics, spec: CaptureSpec): Boolean {
        val map = ch.get(CameraCharacteristics.SCALER_STREAM_CONFIGURATION_MAP) ?: return false
        val sizes = map.getOutputSizes(MediaRecorder::class.java) ?: return false
        return sizes.any { it.width == spec.width && it.height == spec.height }
    }

    /** (35 mm-equivalent focal length, horizontal field of view of 16:9 video) of the focal length nearest a main lens. */
    private fun optics(ch: CameraCharacteristics): Pair<Float, Float>? {
        val focals = ch.get(CameraCharacteristics.LENS_INFO_AVAILABLE_FOCAL_LENGTHS) ?: return null
        val size = ch.get(CameraCharacteristics.SENSOR_INFO_PHYSICAL_SIZE) ?: return null
        val pixels = ch.get(CameraCharacteristics.SENSOR_INFO_PIXEL_ARRAY_SIZE)
        val active = ch.get(CameraCharacteristics.SENSOR_INFO_ACTIVE_ARRAY_SIZE)
        val fx = if (pixels != null && active != null && pixels.width > 0) active.width().toFloat() / pixels.width else 1f
        val fy = if (pixels != null && active != null && pixels.height > 0) active.height().toFloat() / pixels.height else 1f
        val w = size.width * fx
        val h = size.height * fy
        val diag = hypot(w, h)
        if (diag <= 0f) return null
        val f = focals.minByOrNull { abs(it * FULL_FRAME_DIAGONAL / diag - MAIN_EQUIV_MM) } ?: return null
        if (f <= 0f) return null
        val hfov = Math.toDegrees(2.0 * atan(w / (2.0 * f))).toFloat()
        return f * FULL_FRAME_DIAGONAL / diag to hfov
    }
}
