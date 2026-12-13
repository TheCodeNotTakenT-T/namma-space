package com.rpk.nammacapture.camera

import com.rpk.nammacapture.settings.CaptureSpec
import com.rpk.nammacapture.settings.ExposurePlan
import com.rpk.nammacapture.settings.LightMode
import com.rpk.nammacapture.settings.Resolution
import com.rpk.nammacapture.settings.VideoCodec
import android.annotation.SuppressLint
import android.content.Context
import android.graphics.ImageFormat
import android.graphics.SurfaceTexture
import android.hardware.camera2.CameraCaptureSession
import android.hardware.camera2.CameraCharacteristics
import android.hardware.camera2.CameraDevice
import android.hardware.camera2.CameraManager
import android.hardware.camera2.CameraMetadata
import android.hardware.camera2.CaptureRequest
import android.hardware.camera2.CaptureResult
import android.hardware.camera2.TotalCaptureResult
import android.hardware.camera2.params.ColorSpaceTransform
import android.hardware.camera2.params.DynamicRangeProfiles
import android.hardware.camera2.params.OutputConfiguration
import android.hardware.camera2.params.RggbChannelVector
import android.hardware.camera2.params.SessionConfiguration
import android.hardware.display.DisplayManager
import android.media.ImageReader
import android.media.MediaCodec
import android.media.MediaCodecInfo
import android.media.MediaRecorder
import android.os.Build
import android.os.Handler
import android.os.HandlerThread
import android.os.SystemClock
import android.util.Range
import android.util.Size
import android.view.Display
import android.view.Surface
import com.rpk.nammacapture.analysis.LumaFrame
import com.rpk.nammacapture.settings.Rules
import java.io.File
import java.io.FileDescriptor
import java.util.Locale
import java.util.concurrent.Executor
import kotlin.math.abs
import kotlin.math.max
import kotlin.math.min
import kotlin.math.roundToInt

/** State of one locked setting, shown as a chip ("AE 🔒") and written to the report. */
enum class LockState { READY, LOCKED, LIMITED, REFUSED }

data class Control(
    val key: String,          // "AE", "AWB", "AF", "1×"
    val state: LockState,
    val value: String = "",   // "1/250 · ISO 640", "2.0 m", ...
    val note: String? = null, // what the phone would not do, in plain words
)

/** What the camera is and can do, known as soon as it opens. */
data class CameraInfo(
    val label: String,
    val cameraId: String,
    val physicalId: String?,
    val pin: LensPin,
    val equivFocalMm: Float,
    val hfovDeg: Float,
    val hardwareLevel: String,
    val ois: Boolean,
    val fpsRange: String,
    val analysisStream: Boolean,
    val orientationHint: Int,
    /** Before locking: READY where the phone allows the lock, LIMITED or REFUSED (with a note) where it does not. */
    val controls: List<Control>,
    /** The main lens can record 3840x2160 at 30 fps. */
    val supports4k: Boolean = false,
)

/** What the camera was actually locked to for one recording, checked against its capture results. */
data class LockInfo(
    val controls: List<Control>,
    /** Every setting the phone refused or only partly allowed, as sentences for the screen and the report. */
    val notes: List<String>,
    val exposureNs: Long,
    val iso: Int,
    val manualExposure: Boolean,
    val underexposed: Boolean,
    val focusDiopters: Float?,
    val flicker: String?,
    /** Whether [flicker] came from the camera's scene statistics (true) or the local mains default (false). */
    val flickerDetected: Boolean = false,
    /** The Light setting this take was locked with. */
    val plan: ExposurePlan = ExposurePlan(),
    /** The room light check's choice; null when the starting view alone set the exposure. */
    val room: RoomExposure? = null,
)

/** One frame's capture result while recording: lock integrity and dropped frames. */
data class FrameStatus(val lockProblem: String?, val droppedFrames: Int)

/**
 * Camera2 directly, for full manual control. The main 1x lens only (pinned by physical id when the phone has several),
 * 1920x1080 at a constant 30 fps, SDR, H.264 into MP4 through MediaRecorder. Before recording, auto exposure and white
 * balance meter a representative view for ~2 s; then exposure (manual: one flicker period, 1/100 s at 50 Hz, under mains light, else 1/250 s; ISO
 * capped at 3200), white balance and focus (~2 m or hyperfocal) are locked for the whole video. Electronic stabilisation,
 * distortion correction, digital zoom, scene modes, effects and the torch are off. A small YUV stream feeds the live
 * quality analysis.
 */
class CameraController(
    private val context: Context,
    initialSpec: CaptureSpec,
    private val listener: Listener,
) {
    /** What is recorded (1080p or 4K): changed only between takes, through [reconfigure]. */
    @Volatile var spec: CaptureSpec = initialSpec
        private set
    /** How the next take's exposure is chosen (the Light setting); read when the locks are applied. */
    @Volatile var plan: ExposurePlan = ExposurePlan()
    /** The exposure for the whole room, given what was metered on the starting view; null: use what was metered. */
    @Volatile var roomExposure: (metered: Double) -> RoomExposure? = { null }
    interface Listener {
        fun onCameraOpened(info: CameraInfo)
        fun onCameraError(message: String)
        /** On the analysis thread; the frame's buffer is reused after this returns. */
        fun onAnalysisFrame(frame: LumaFrame)
        fun onLocked(lock: LockInfo)
        fun onFrameStatus(status: FrameStatus)
        fun onRecordingStarted(startNanos: Long)
        fun onRecordingFinished(files: List<VideoFileSink.SavedFile>, problem: String?)
        /** Metering (or the short wait before recording) was cut off by close(): nothing was recorded. */
        fun onMeteringCancelled()
    }

    private val manager = context.getSystemService(CameraManager::class.java)
    private val cameraThread = HandlerThread("namma-camera").apply { start() }
    private val cameraHandler = Handler(cameraThread.looper)
    private val cameraExecutor = Executor { cameraHandler.post(it) }
    private val analysisThread = HandlerThread("namma-analysis").apply { start() }
    private val analysisHandler = Handler(analysisThread.looper)

    private var previewSurface: Surface? = null
    private var recorderSurface: Surface? = null
    @Volatile private var reader: ImageReader? = null
    private var device: CameraDevice? = null
    private var session: CameraCaptureSession? = null
    private var choice: CameraChoice? = null
    private var attempts: List<Pair<CameraChoice, Boolean>> = emptyList()
    private var fpsRange = Range(spec.fps, spec.fps)
    private var orientationHint = 0
    private var opening = false

    private var lastTexture: SurfaceTexture? = null
    /** The screen wants the camera open (between open() and close()); reconfigure only reopens then. */
    private var wantOpen = false
    /** Bumped by close() and reconfigure(): callbacks of an older open or session are ignored. Camera thread only. */
    private var generation = 0
    private var lock: LockTargets? = null
    @Volatile private var lastResult: TotalCaptureResult? = null
    private val meter = StartMeter()
    private var requestTag = Any()
    private var recorder: MediaRecorder? = null
    private var sink: VideoFileSink? = null
    private var currentPart: VideoFileSink.Part? = null
    private var nextPart: VideoFileSink.Part? = null
    @Volatile var recording = false
        private set
    private var lastTimestamp = 0L
    private var resultsSinceLock = 0
    private var baselineExposure: Pair<Long, Int>? = null
    private var firstActiveLens: String? = null
    private var lumaBuffer = ByteArray(0)
    private var lastAnalysedNs = 0L
    private var baselineFocal: Float? = null
    /** The exposure time of the latest frame (ns), for the motion-blur prediction. */
    @Volatile var liveExposureNs: Long = 0L
        private set
    @Volatile var liveIso: Int = 0
        private set
    /** Focus distance of the latest frame, diopters (1 / metres). */
    @Volatile var liveFocusDiopters: Float = Float.NaN
        private set
    /**
     * True when frame timestamps are on the same clock as SystemClock.elapsedRealtimeNanos (SENSOR_INFO_TIMESTAMP_SOURCE
     * REALTIME): analysed frames then get exact video times.
     */
    @Volatile var realtimeTimestamps = false
        private set

    private class LockTargets(
        val manualExposure: Boolean,
        val exposureNs: Long,
        val iso: Int,
        val underexposed: Boolean,
        val aeLock: Boolean,
        val wbGains: RggbChannelVector?,
        val wbTransform: ColorSpaceTransform?,
        val awbLock: Boolean,
        val focusDiopters: Float?,
        val focusNote: String?,
        /** Mains flicker the shutter was matched to (50 or 60 Hz), 0 when the light is steady. */
        val flickerHz: Int,
        val flickerDetected: Boolean,
        val overexposed: Boolean,
        val plan: ExposurePlan,
        val room: RoomExposure?,
    )

    // ================================================================ opening

    fun open(surfaceTexture: SurfaceTexture) = cameraHandler.post {
        wantOpen = true
        lastTexture = surfaceTexture
        if (device != null || opening) return@post
        try {
            surfaceTexture.setDefaultBufferSize(PREVIEW_WIDTH, PREVIEW_HEIGHT)   // the preview stays 1080p, also for 4K
            previewSurface?.release()
            previewSurface = Surface(surfaceTexture)
        } catch (e: Exception) {
            // The preview texture was already destroyed (the screen went away): the next attachPreview opens again.
            lastTexture = null
            return@post
        }
        val choices = runCatching { MainCameraPicker.candidates(manager, spec) }.getOrDefault(emptyList())
        if (choices.isEmpty()) {
            listener.onCameraError(
                "No main 1× lens that records ${spec.width}x${spec.height} was found. The app does not film with the " +
                    "ultra-wide or tele lens."
            )
            return@post
        }
        // Every main-lens option with the analysis stream first, then without it (the app then analyses the preview).
        attempts = choices.map { it to true } + choices.map { it to false }
        tryAttempt(0)
    }

    @SuppressLint("MissingPermission")
    private fun tryAttempt(index: Int) {
        if (index >= attempts.size) {
            opening = false
            listener.onCameraError("This phone refused every ${spec.resolution.label} recording setup for its main lens.")
            return
        }
        val (candidate, withAnalysis) = attempts[index]
        opening = true
        val gen = generation
        try {
            manager.openCamera(candidate.cameraId, object : CameraDevice.StateCallback() {
                override fun onOpened(camera: CameraDevice) {
                    // An open from before a close or a resolution change: never let it take over the camera.
                    if (gen != generation) {
                        camera.close()
                        return
                    }
                    device = camera
                    configure(camera, candidate, withAnalysis, index, gen)
                }

                override fun onDisconnected(camera: CameraDevice) {
                    camera.close()
                    if (gen != generation || (device != null && device !== camera)) return
                    if (device === camera) device = null
                    opening = false
                    if (!recording) {
                        meter.cancel()
                        lock = null
                        listener.onCameraError("Camera disconnected. Try again.")
                    }
                }

                override fun onError(camera: CameraDevice, error: Int) {
                    camera.close()
                    if (gen != generation || (device != null && device !== camera)) return
                    if (device === camera) device = null
                    opening = false
                    meter.cancel()
                    if (!recording) lock = null
                    listener.onCameraError(
                        if (error == ERROR_CAMERA_IN_USE || error == ERROR_MAX_CAMERAS_IN_USE) "Another app is using the camera."
                        else "The camera stopped (error $error). Try again."
                    )
                }
            }, cameraHandler)
        } catch (e: Exception) {
            opening = false
            listener.onCameraError("Could not open the camera: ${e.message}")
        }
    }

    private fun configure(camera: CameraDevice, c: CameraChoice, withAnalysis: Boolean, index: Int, gen: Int) {
        fpsRange = pickFpsRange(c.logicalCharacteristics)
        orientationHint = orientationHint(c.logicalCharacteristics)
        val persistent = recorderSurface ?: run {
            // Primed with a throwaway recorder at the recording size; an encoder that refuses that size (4K on some
            // phones) is reported, never a crash, and the surface is only kept once primed.
            val fresh = MediaCodec.createPersistentInputSurface()
            try {
                primeRecorderSurface(fresh)
            } catch (e: Exception) {
                fresh.release()
                camera.close()
                device = null
                opening = false
                listener.onCameraError("The video encoder refused ${spec.summary}: ${e.message}")
                return
            }
            recorderSurface = fresh
            fresh
        }
        reader?.close()
        reader = if (withAnalysis) analysisReader(analysisSize(c.characteristics)) else null

        val outputs = listOfNotNull(previewSurface, reader?.surface, persistent).map { s ->
            OutputConfiguration(s).apply {
                if (c.physicalId != null) setPhysicalCameraId(c.physicalId)  // pin the main lens itself
                if (Build.VERSION.SDK_INT >= 33) dynamicRangeProfile = DynamicRangeProfiles.STANDARD  // SDR, never HDR
            }
        }
        val callback = object : CameraCaptureSession.StateCallback() {
            override fun onConfigured(s: CameraCaptureSession) {
                if (gen != generation || device !== camera) {
                    s.close()
                    return
                }
                session = s
                choice = c
                opening = false
                realtimeTimestamps = c.characteristics.get(CameraCharacteristics.SENSOR_INFO_TIMESTAMP_SOURCE) ==
                    CameraMetadata.SENSOR_INFO_TIMESTAMP_SOURCE_REALTIME
                try {
                    s.setRepeatingRequest(request(recording = false), resultCallback, cameraHandler)
                } catch (e: Exception) {
                    listener.onCameraError("The camera would not start its preview: ${e.message}")
                    return
                }
                listener.onCameraOpened(info(c, withAnalysis))
            }

            override fun onConfigureFailed(s: CameraCaptureSession) {
                s.close()
                camera.close()
                if (gen != generation) return
                if (device === camera) device = null
                tryAttempt(index + 1)
            }
        }
        try {
            camera.createCaptureSession(SessionConfiguration(SessionConfiguration.SESSION_REGULAR, outputs, cameraExecutor, callback))
        } catch (e: Exception) {
            camera.close()
            if (gen != generation) return
            if (device === camera) device = null
            tryAttempt(index + 1)
        }
    }

    private fun analysisReader(size: Size) =
        ImageReader.newInstance(size.width, size.height, ImageFormat.YUV_420_888, 3).apply {
            setOnImageAvailableListener({ r ->
                if (r !== reader) return@setOnImageAvailableListener
                val image = try { r.acquireLatestImage() } catch (_: IllegalStateException) { null }
                    ?: return@setOnImageAvailableListener
                // At most ANALYSIS_MAX_HZ: the rest of the CPU stays with the camera and the encoder.
                if (image.timestamp - lastAnalysedNs < (1e9 / Rules.ANALYSIS_MAX_HZ).toLong() - 5_000_000L) {
                    image.close()
                    return@setOnImageAvailableListener
                }
                lastAnalysedNs = image.timestamp
                try {
                    val plane = image.planes[0]
                    val w = image.width
                    val h = image.height
                    if (lumaBuffer.size != w * h) lumaBuffer = ByteArray(w * h)
                    val buf = plane.buffer
                    val row = plane.rowStride
                    val px = plane.pixelStride
                    if (px == 1) {
                        for (y in 0 until h) {
                            buf.position(y * row)
                            buf.get(lumaBuffer, y * w, w)
                        }
                    } else {
                        for (y in 0 until h) for (x in 0 until w) lumaBuffer[y * w + x] = buf.get(y * row + x * px)
                    }
                    if (r === reader) listener.onAnalysisFrame(LumaFrame(w, h, lumaBuffer, image.timestamp))
                } finally {
                    image.close()
                }
            }, analysisHandler)
        }

    // ================================================================ capabilities

    private fun caps(c: CameraChoice) =
        c.logicalCharacteristics.get(CameraCharacteristics.REQUEST_AVAILABLE_CAPABILITIES) ?: IntArray(0)

    /**
     * The most light the locked video can gather (exposure ns x ISO): the longest allowed shutter at the highest allowed
     * ISO. 0 when the phone has no manual sensor control (its own auto exposure is then locked as metered).
     */
    fun lightCeiling(p: ExposurePlan = plan): Pair<Double, Boolean> {
        val c = choice ?: return 0.0 to false
        if (!manualSensor(c)) return 0.0 to false
        val exp = c.characteristics.get(CameraCharacteristics.SENSOR_INFO_EXPOSURE_TIME_RANGE)!!
        val iso = c.characteristics.get(CameraCharacteristics.SENSOR_INFO_SENSITIVITY_RANGE)!!
        return ExposureMath.ceiling(p, spec.defaultPeriodNs, spec.preferredExposureNs, exp.upper, iso.lower, iso.upper)
    }

    /** The main lens can record 4K at 30 fps through MediaRecorder. */
    private fun supports4k(c: CameraChoice): Boolean {
        val map = c.characteristics.get(CameraCharacteristics.SCALER_STREAM_CONFIGURATION_MAP) ?: return false
        val size = Size(Resolution.UHD.width, Resolution.UHD.height)
        val sizes = map.getOutputSizes(MediaRecorder::class.java) ?: return false
        if (sizes.none { it == size }) return false
        val minFrame = runCatching { map.getOutputMinFrameDuration(MediaRecorder::class.java, size) }.getOrDefault(0L)
        return minFrame <= 1_000_000_000L / spec.fps + 1_000_000L
    }

    private fun manualSensor(c: CameraChoice) =
        caps(c).contains(CameraCharacteristics.REQUEST_AVAILABLE_CAPABILITIES_MANUAL_SENSOR) &&
            c.characteristics.get(CameraCharacteristics.SENSOR_INFO_EXPOSURE_TIME_RANGE) != null &&
            c.characteristics.get(CameraCharacteristics.SENSOR_INFO_SENSITIVITY_RANGE) != null

    private fun manualWhiteBalance(c: CameraChoice) =
        caps(c).contains(CameraCharacteristics.REQUEST_AVAILABLE_CAPABILITIES_MANUAL_POST_PROCESSING)

    private fun aeLockAvailable(c: CameraChoice) = c.logicalCharacteristics.get(CameraCharacteristics.CONTROL_AE_LOCK_AVAILABLE) == true
    private fun awbLockAvailable(c: CameraChoice) = c.logicalCharacteristics.get(CameraCharacteristics.CONTROL_AWB_LOCK_AVAILABLE) == true
    private fun minFocus(c: CameraChoice) = c.characteristics.get(CameraCharacteristics.LENS_INFO_MINIMUM_FOCUS_DISTANCE) ?: 0f
    private fun afOff(c: CameraChoice) =
        (c.characteristics.get(CameraCharacteristics.CONTROL_AF_AVAILABLE_MODES) ?: IntArray(0)).contains(CameraMetadata.CONTROL_AF_MODE_OFF)
    private fun focusCalibrated(c: CameraChoice) =
        c.characteristics.get(CameraCharacteristics.LENS_INFO_FOCUS_DISTANCE_CALIBRATION) !=
            CameraMetadata.LENS_INFO_FOCUS_DISTANCE_CALIBRATION_UNCALIBRATED

    /** What the phone allows, before anything is locked. */
    private fun capabilityControls(c: CameraChoice): List<Control> {
        val ae = when {
            manualSensor(c) -> Control("AE", LockState.READY, "manual")
            aeLockAvailable(c) -> Control("AE", LockState.LIMITED, "lock only",
                "This phone has no manual shutter: exposure is locked at its own metered values, which may be slower than 1/100 s")
            else -> Control("AE", LockState.REFUSED, "", "This phone cannot lock exposure")
        }
        val awb = when {
            manualWhiteBalance(c) || awbLockAvailable(c) -> Control("AWB", LockState.READY)
            else -> Control("AWB", LockState.REFUSED, "", "This phone cannot lock white balance")
        }
        val af = when {
            minFocus(c) <= 0f -> Control("AF", LockState.READY, "fixed")
            !afOff(c) -> Control("AF", LockState.REFUSED, "", "This phone cannot lock focus")
            !focusCalibrated(c) -> Control("AF", LockState.LIMITED, "",
                "Focus will be held where autofocus settles (this lens has no distance scale)")
            else -> Control("AF", LockState.READY)
        }
        val lens = when (c.pin) {
            LensPin.STANDALONE, LensPin.PHYSICAL -> Control("1×", LockState.READY, "${c.equivFocalMm.roundToInt()} mm")
            LensPin.LOGICAL_1X -> Control("1×", LockState.LIMITED, "${c.equivFocalMm.roundToInt()} mm",
                "This phone does not let apps pin its main lens: the app holds 1× zoom and stops the take if the lens switches")
        }
        return listOf(ae, awb, af, lens)
    }

    private fun info(c: CameraChoice, withAnalysis: Boolean): CameraInfo {
        val level = when (c.logicalCharacteristics.get(CameraCharacteristics.INFO_SUPPORTED_HARDWARE_LEVEL)) {
            CameraCharacteristics.INFO_SUPPORTED_HARDWARE_LEVEL_LEGACY -> "LEGACY"
            CameraCharacteristics.INFO_SUPPORTED_HARDWARE_LEVEL_LIMITED -> "LIMITED"
            CameraCharacteristics.INFO_SUPPORTED_HARDWARE_LEVEL_FULL -> "FULL"
            CameraCharacteristics.INFO_SUPPORTED_HARDWARE_LEVEL_3 -> "LEVEL_3"
            else -> "EXTERNAL"
        }
        return CameraInfo(
            label = c.label, cameraId = c.cameraId, physicalId = c.physicalId, pin = c.pin, equivFocalMm = c.equivFocalMm,
            hfovDeg = c.hfovDeg, hardwareLevel = level, ois = oisMode(c) == CameraMetadata.LENS_OPTICAL_STABILIZATION_MODE_ON,
            fpsRange = "${fpsRange.lower}-${fpsRange.upper}", analysisStream = withAnalysis, orientationHint = orientationHint,
            controls = capabilityControls(c), supports4k = supports4k(c),
        )
    }

    private fun oisMode(c: CameraChoice): Int {
        val modes = c.characteristics.get(CameraCharacteristics.LENS_INFO_AVAILABLE_OPTICAL_STABILIZATION) ?: IntArray(0)
        return if (spec.keepOis && modes.contains(CameraMetadata.LENS_OPTICAL_STABILIZATION_MODE_ON))
            CameraMetadata.LENS_OPTICAL_STABILIZATION_MODE_ON else CameraMetadata.LENS_OPTICAL_STABILIZATION_MODE_OFF
    }

    // ================================================================ requests

    private fun request(recording: Boolean): CaptureRequest {
        val camera = device ?: throw IllegalStateException("camera closed")
        val c = choice ?: throw IllegalStateException("no camera chosen")
        val b = camera.createCaptureRequest(CameraDevice.TEMPLATE_RECORD)
        previewSurface?.let { b.addTarget(it) }
        reader?.let { b.addTarget(it.surface) }
        if (recording) recorderSurface?.let { b.addTarget(it) }

        // Plain video: no scene modes (night, portrait, beauty), no effects, no bokeh, no torch, no digital zoom.
        b.set(CaptureRequest.CONTROL_MODE, CameraMetadata.CONTROL_MODE_AUTO)
        b.set(CaptureRequest.CONTROL_SCENE_MODE, CameraMetadata.CONTROL_SCENE_MODE_DISABLED)
        b.set(CaptureRequest.CONTROL_EFFECT_MODE, CameraMetadata.CONTROL_EFFECT_MODE_OFF)
        if (Build.VERSION.SDK_INT >= 30)
            b.set(CaptureRequest.CONTROL_EXTENDED_SCENE_MODE, CameraMetadata.CONTROL_EXTENDED_SCENE_MODE_DISABLED)
        b.set(CaptureRequest.FLASH_MODE, CameraMetadata.FLASH_MODE_OFF)
        b.set(CaptureRequest.CONTROL_AE_TARGET_FPS_RANGE, fpsRange)
        // Electronic (and preview) stabilisation crop and warp every frame differently: always off. OIS is fine.
        b.set(CaptureRequest.CONTROL_VIDEO_STABILIZATION_MODE, CameraMetadata.CONTROL_VIDEO_STABILIZATION_MODE_OFF)
        b.set(CaptureRequest.LENS_OPTICAL_STABILIZATION_MODE, oisMode(c))
        if (spec.distortionCorrectionOff) {
            val modes = c.characteristics.get(CameraCharacteristics.DISTORTION_CORRECTION_AVAILABLE_MODES) ?: IntArray(0)
            if (modes.contains(CameraMetadata.DISTORTION_CORRECTION_MODE_OFF))
                b.set(CaptureRequest.DISTORTION_CORRECTION_MODE, CameraMetadata.DISTORTION_CORRECTION_MODE_OFF)
        }
        if (c.physicalId == null) {
            val zoom = if (Build.VERSION.SDK_INT >= 30) c.logicalCharacteristics.get(CameraCharacteristics.CONTROL_ZOOM_RATIO_RANGE) else null
            if (Build.VERSION.SDK_INT >= 30 && zoom != null && zoom.contains(1f))
                b.set(CaptureRequest.CONTROL_ZOOM_RATIO, 1f)   // 1x: the main lens, no crop
            else c.logicalCharacteristics.get(CameraCharacteristics.SENSOR_INFO_ACTIVE_ARRAY_SIZE)?.let {
                b.set(CaptureRequest.SCALER_CROP_REGION, android.graphics.Rect(0, 0, it.width(), it.height()))  // no digital zoom
            }
        }

        val t = lock
        if (t == null) {
            // Metering: let the phone find exposure, white balance and focus on a representative view.
            b.set(CaptureRequest.CONTROL_AE_MODE, CameraMetadata.CONTROL_AE_MODE_ON)
            b.set(CaptureRequest.CONTROL_AE_ANTIBANDING_MODE, CameraMetadata.CONTROL_AE_ANTIBANDING_MODE_AUTO)
            b.set(CaptureRequest.CONTROL_AE_LOCK, false)
            b.set(CaptureRequest.CONTROL_AWB_MODE, CameraMetadata.CONTROL_AWB_MODE_AUTO)
            b.set(CaptureRequest.CONTROL_AWB_LOCK, false)
            val af = c.characteristics.get(CameraCharacteristics.CONTROL_AF_AVAILABLE_MODES) ?: IntArray(0)
            if (af.contains(CameraMetadata.CONTROL_AF_MODE_CONTINUOUS_VIDEO))
                b.set(CaptureRequest.CONTROL_AF_MODE, CameraMetadata.CONTROL_AF_MODE_CONTINUOUS_VIDEO)
        } else {
            if (t.manualExposure) {
                b.set(CaptureRequest.CONTROL_AE_MODE, CameraMetadata.CONTROL_AE_MODE_OFF)
                b.set(CaptureRequest.SENSOR_EXPOSURE_TIME, t.exposureNs)
                b.set(CaptureRequest.SENSOR_SENSITIVITY, t.iso)
                b.set(CaptureRequest.SENSOR_FRAME_DURATION, spec.frameDurationNs)  // constant 30 fps
            } else {
                b.set(CaptureRequest.CONTROL_AE_MODE, CameraMetadata.CONTROL_AE_MODE_ON)
                b.set(CaptureRequest.CONTROL_AE_LOCK, t.aeLock)
            }
            if (t.wbGains != null && t.wbTransform != null) {
                b.set(CaptureRequest.CONTROL_AWB_MODE, CameraMetadata.CONTROL_AWB_MODE_OFF)
                b.set(CaptureRequest.COLOR_CORRECTION_MODE, CameraMetadata.COLOR_CORRECTION_MODE_TRANSFORM_MATRIX)
                b.set(CaptureRequest.COLOR_CORRECTION_GAINS, t.wbGains)
                b.set(CaptureRequest.COLOR_CORRECTION_TRANSFORM, t.wbTransform)
            } else {
                b.set(CaptureRequest.CONTROL_AWB_MODE, CameraMetadata.CONTROL_AWB_MODE_AUTO)
                b.set(CaptureRequest.CONTROL_AWB_LOCK, t.awbLock)
            }
            if (t.focusDiopters != null) {
                b.set(CaptureRequest.CONTROL_AF_MODE, CameraMetadata.CONTROL_AF_MODE_OFF)
                b.set(CaptureRequest.LENS_FOCUS_DISTANCE, t.focusDiopters)
            }
        }
        // Queued preview results can arrive after the lock, even in the very same session.
        requestTag = Any()
        b.setTag(requestTag)
        return b.build()
    }

    private val resultCallback = object : CameraCaptureSession.CaptureCallback() {
        override fun onCaptureCompleted(s: CameraCaptureSession, request: CaptureRequest, result: TotalCaptureResult) {
            if (s !== session || request.tag !== requestTag) return
            lastResult = result
            result.get(CaptureResult.SENSOR_EXPOSURE_TIME)?.let { liveExposureNs = it }
            result.get(CaptureResult.SENSOR_SENSITIVITY)?.let { liveIso = it }
            result.get(CaptureResult.LENS_FOCUS_DISTANCE)?.let { liveFocusDiopters = it }
            if (!recording) return
            resultsSinceLock++
            val ts = result.get(CaptureResult.SENSOR_TIMESTAMP) ?: return
            var dropped = 0
            val frame = spec.frameDurationNs
            if (lastTimestamp != 0L) {
                val gap = ts - lastTimestamp
                if (gap > frame * 3 / 2) dropped = ((gap + frame / 2) / frame - 1).toInt()
            }
            lastTimestamp = ts
            val problem = lockProblem(result)
            if (problem != null || dropped > 0) listener.onFrameStatus(FrameStatus(problem, dropped))
        }
    }

    /** What, if anything, moved away from the locked values in this recorded frame. */
    private fun lockProblem(r: TotalCaptureResult): String? {
        val t = lock ?: return null
        if (t.manualExposure) {
            val exp = r.get(CaptureResult.SENSOR_EXPOSURE_TIME)
            val iso = r.get(CaptureResult.SENSOR_SENSITIVITY)
            if (exp != null && iso != null) {
                val base = baselineExposure ?: (exp to iso).also { baselineExposure = it }
                if (abs(exp - base.first) > base.first / 20 || abs(iso - base.second) > base.second / 20) return "Exposure changed"
            }
        } else if (t.aeLock) {
            val ae = r.get(CaptureResult.CONTROL_AE_STATE)
            if (ae != null && ae != CameraMetadata.CONTROL_AE_STATE_LOCKED) return "Exposure lock released"
        }
        if (t.wbGains == null && t.awbLock) {
            val awb = r.get(CaptureResult.CONTROL_AWB_STATE)
            if (awb != null && awb != CameraMetadata.CONTROL_AWB_STATE_LOCKED) return "White balance lock released"
        }
        if (t.focusDiopters != null) {
            val afMode = r.get(CaptureResult.CONTROL_AF_MODE)
            val fd = r.get(CaptureResult.LENS_FOCUS_DISTANCE)
            if (afMode != null && afMode != CameraMetadata.CONTROL_AF_MODE_OFF) return "Autofocus switched on"
            if (fd != null && abs(fd - t.focusDiopters) > 0.05f) return "Focus moved"
        }
        if (choice?.pin == LensPin.LOGICAL_1X) {
            val active = r.get(CaptureResult.LOGICAL_MULTI_CAMERA_ACTIVE_PHYSICAL_ID)
            if (active != null) {
                val first = firstActiveLens ?: active.also { firstActiveLens = it }
                if (active != first) return "The phone switched lenses"
            }
        }
        r.get(CaptureResult.LENS_FOCAL_LENGTH)?.let { f ->
            val base = baselineFocal ?: f.also { baselineFocal = it }
            if (abs(f - base) > Rules.FOCAL_CHANGE_MM) return "The lens changed by itself"
        }
        if (r.get(CaptureResult.FLASH_STATE) == CameraMetadata.FLASH_STATE_FIRED) return "The torch fired"
        return null
    }

    // ================================================================ metering and locking

    /** Meter ~2 s on the current view, lock everything, then start recording to [clipName]. */
    fun meterThenRecord(clipName: String) = cameraHandler.post {
        if (recording) return@post
        val take = meter.begin(clipName, SystemClock.elapsedRealtime(),
            session != null && device != null && choice != null, listener::onCameraError) ?: return@post
        lock = null
        lastResult = null
        try {
            session?.setRepeatingRequest(request(recording = false), resultCallback, cameraHandler)
        } catch (e: Exception) {
            meter.cancel()
            listener.onCameraError("Could not start metering: ${e.message}")
            return@post
        }
        cameraHandler.postDelayed(meterTick(take), 100)
    }

    private fun meterTick(take: StartMeter.Take): Runnable = object : Runnable {
        override fun run() {
            if (!meter.owns(take)) return
            val elapsed = SystemClock.elapsedRealtime() - take.startedMs
            val r = lastResult
            val ae = r?.get(CaptureResult.CONTROL_AE_STATE)
            val awb = r?.get(CaptureResult.CONTROL_AWB_STATE)
            val settled = r != null &&
                (ae == null || ae == CameraMetadata.CONTROL_AE_STATE_CONVERGED || ae == CameraMetadata.CONTROL_AE_STATE_FLASH_REQUIRED) &&
                (awb == null || awb == CameraMetadata.CONTROL_AWB_STATE_CONVERGED)
            when {
                elapsed >= spec.meterMs && (settled || elapsed >= spec.meterMaxMs) && r != null -> applyLock(take, r)
                elapsed >= spec.meterMaxMs + 2_000 -> {
                    meter.cancel()
                    listener.onCameraError("The camera produced no frames to meter. Try again.")
                }
                else -> cameraHandler.postDelayed(this, 100)
            }
        }
    }

    private fun applyLock(take: StartMeter.Take, metered: TotalCaptureResult) {
        val c = choice ?: return
        val targets = lockTargets(metered, c)
        lock = targets
        resultsSinceLock = 0
        baselineExposure = null
        firstActiveLens = null
        baselineFocal = null
        lastResult = null
        try {
            session?.setRepeatingRequest(request(recording = false), resultCallback, cameraHandler)
        } catch (e: Exception) {
            lock = null
            meter.cancel()
            listener.onCameraError("Could not lock the camera: ${e.message}")
            return
        }
        // Give the locked values half a second to reach the sensor, check them, then record.
        cameraHandler.postDelayed({
            if (!meter.complete(take)) return@postDelayed
            listener.onLocked(verify(c, targets, lastResult, metered))
            startRecording(take.clip)
        }, 500)
    }

    private fun lockTargets(r: TotalCaptureResult, c: CameraChoice): LockTargets {
        val ch = c.characteristics
        val measuredNs = r.get(CaptureResult.SENSOR_EXPOSURE_TIME)?.takeIf { it > 0 }
        val measuredIso = r.get(CaptureResult.SENSOR_SENSITIVITY)?.takeIf { it > 0 }
        val meteredExp = measuredNs ?: spec.defaultPeriodNs
        val meteredIso = measuredIso ?: 100
        // Never set ISO 100 just because a device withheld AE metadata.
        val manual = manualSensor(c) && (plan.mode == LightMode.MANUAL || (measuredNs != null && measuredIso != null))
        var exposure = meteredExp
        var iso = meteredIso
        var underexposed = false
        var overexposed = false
        var room: RoomExposure? = null
        val (flickerHz, flickerDetected) = flickerOf(r, meteredExp)
        if (manual) {
            val expRange = ch.get(CameraCharacteristics.SENSOR_INFO_EXPOSURE_TIME_RANGE)!!
            val isoRange = ch.get(CameraCharacteristics.SENSOR_INFO_SENSITIVITY_RANGE)!!
            val meteredLight = meteredExp.toDouble() * meteredIso
            if (plan.mode != LightMode.MANUAL) room = roomExposure(meteredLight)
            val x = ExposureMath.choose(
                meteredExp, meteredIso, flickerHz, plan, spec.defaultPeriodNs, spec.preferredExposureNs,
                expRange.lower, expRange.upper, isoRange.lower, isoRange.upper, room?.light ?: meteredLight,
            )
            exposure = x.exposureNs
            iso = x.iso
            underexposed = x.underexposed
            overexposed = x.overexposed
        }
        val gains = if (manualWhiteBalance(c)) r.get(CaptureResult.COLOR_CORRECTION_GAINS) else null
        val transform = if (manualWhiteBalance(c)) r.get(CaptureResult.COLOR_CORRECTION_TRANSFORM) else null

        var focusNote: String? = null
        val focus: Float? = when {
            minFocus(c) <= 0f || !afOff(c) -> null
            focusCalibrated(c) -> {
                val hyper = ch.get(CameraCharacteristics.LENS_INFO_HYPERFOCAL_DISTANCE) ?: 0f   // diopters
                val hyperM = if (hyper > 0f) 1f / hyper else Float.NaN
                val metres = if (!hyperM.isNaN() && hyperM in spec.hyperfocalMinM..spec.hyperfocalMaxM) hyperM else spec.focusMetres
                (1f / metres).coerceAtMost(minFocus(c))
            }
            else -> {
                // No distance scale: hold where autofocus settled, but never nearer than nearestFocusM (in the lens's own
                // units, which still run from 0 = infinity upwards like diopters), so the far side of the room stays sharp.
                val settled = r.get(CaptureResult.LENS_FOCUS_DISTANCE)
                val farthestNear = 1f / spec.nearestFocusM
                focusNote = if (settled != null && settled > farthestNear) "Focus pushed out to about ${spec.nearestFocusM} m (this lens has no distance scale)"
                    else "Focus held where autofocus settled (this lens has no distance scale)"
                settled?.coerceAtMost(farthestNear)
            }
        }
        return LockTargets(
            manualExposure = manual, exposureNs = exposure, iso = iso, underexposed = underexposed,
            aeLock = !manual && aeLockAvailable(c), wbGains = gains, wbTransform = transform,
            awbLock = gains == null && awbLockAvailable(c), focusDiopters = focus, focusNote = focusNote,
            flickerHz = flickerHz, flickerDetected = flickerDetected, overexposed = overexposed, plan = plan, room = room,
        )
    }

    /**
     * Which mains flicker to match: what the camera's scene statistics report, else what the metered auto exposure
     * implies (with anti-banding on it picks whole flicker periods: multiples of 10 ms at 50 Hz, 8.33 ms at 60 Hz),
     * else the local default. A metered shutter under 8 ms means bright, steady light (daylight): no flicker to match.
     */
    private fun flickerOf(r: TotalCaptureResult, meteredExp: Long): Pair<Int, Boolean> {
        val seen = when (r.get(CaptureResult.STATISTICS_SCENE_FLICKER)) {
            CameraMetadata.STATISTICS_SCENE_FLICKER_50HZ -> 50
            CameraMetadata.STATISTICS_SCENE_FLICKER_60HZ -> 60
            else -> 0
        }
        // The country's mains wins over a phone that reports the other one (it sees flicker, but names it wrongly).
        if (seen > 0) return (if (spec.mainsKnown) spec.defaultMainsHz else seen) to (!spec.mainsKnown || seen == spec.defaultMainsHz)
        return ExposureMath.inferMains(meteredExp, spec.defaultMainsHz) to false
    }

    /** Compare the locked request with what the camera actually did, and say plainly what it would not do. */
    private fun verify(c: CameraChoice, t: LockTargets, r: TotalCaptureResult?, metered: TotalCaptureResult): LockInfo {
        val notes = mutableListOf<String>()
        val resExp = r?.get(CaptureResult.SENSOR_EXPOSURE_TIME)
        val resIso = r?.get(CaptureResult.SENSOR_SENSITIVITY)

        val ae = when {
            t.manualExposure && resExp != null && abs(resExp - t.exposureNs) > t.exposureNs / 10 ->
                Control("AE", LockState.LIMITED, shutter(resExp, resIso),
                    "The phone did not take the manual shutter ${shutterText(t.exposureNs)} (it used ${shutterText(resExp)})")
            t.manualExposure -> Control("AE", LockState.LOCKED, shutter(resExp ?: t.exposureNs, resIso ?: t.iso))
            t.aeLock -> {
                val state = r?.get(CaptureResult.CONTROL_AE_STATE)
                val slow = resExp != null && resExp > spec.maxExposureNs * max(1, t.plan.mode.maxPeriods)
                when {
                    state != null && state != CameraMetadata.CONTROL_AE_STATE_LOCKED ->
                        Control("AE", LockState.REFUSED, "", "This phone did not hold the exposure lock")
                    else -> Control("AE", LockState.LIMITED, shutter(resExp, resIso),
                        "The camera locked its own exposure" +
                            if (slow) " (${shutterText(resExp)}, slower than 1/100 s: turns will smear)" else "")
                }
            }
            else -> Control("AE", LockState.REFUSED, "", "This phone cannot lock exposure")
        }
        val awb = when {
            t.wbGains != null -> {
                val mode = r?.get(CaptureResult.CONTROL_AWB_MODE)
                if (mode != null && mode != CameraMetadata.CONTROL_AWB_MODE_OFF)
                    Control("AWB", LockState.REFUSED, "", "This phone did not take a fixed white balance")
                else Control("AWB", LockState.LOCKED, "fixed")
            }
            t.awbLock -> {
                val state = r?.get(CaptureResult.CONTROL_AWB_STATE)
                if (state != null && state != CameraMetadata.CONTROL_AWB_STATE_LOCKED)
                    Control("AWB", LockState.REFUSED, "", "This phone did not hold the white balance lock")
                else Control("AWB", LockState.LOCKED, "locked")
            }
            else -> Control("AWB", LockState.REFUSED, "", "This phone cannot lock white balance")
        }
        val af = when {
            minFocus(c) <= 0f -> Control("AF", LockState.LOCKED, "fixed lens")
            t.focusDiopters == null -> Control("AF", LockState.REFUSED, "", "This phone cannot lock focus")
            else -> {
                val mode = r?.get(CaptureResult.CONTROL_AF_MODE)
                val fd = r?.get(CaptureResult.LENS_FOCUS_DISTANCE)
                when {
                    mode != null && mode != CameraMetadata.CONTROL_AF_MODE_OFF ->
                        Control("AF", LockState.REFUSED, "", "This phone kept autofocus on")
                    t.focusNote != null -> Control("AF", LockState.LIMITED, "held", t.focusNote)
                    else -> Control("AF", LockState.LOCKED, "%.1f m".format(Locale.US, 1f / max(fd ?: t.focusDiopters, 0.01f)))
                }
            }
        }
        val lens = when (c.pin) {
            LensPin.STANDALONE, LensPin.PHYSICAL -> Control("1×", LockState.LOCKED, "${c.equivFocalMm.roundToInt()} mm")
            LensPin.LOGICAL_1X -> Control("1×", LockState.LIMITED, "${c.equivFocalMm.roundToInt()} mm",
                "This phone does not let apps pin its main lens: 1× zoom is held and a lens switch is reported")
        }
        val controls = listOf(ae, awb, af, lens)
        controls.mapNotNullTo(notes) { it.note }
        // The light check chooses exposure. A prediction here would also be read
        // as a finding at Stop, even when the recorded highlights were intact.
        if (t.plan.mode == LightMode.MANUAL && t.plan.shutter.periods == 0 && t.flickerHz > 0)
            notes += "Manual 1/250 s under ${t.flickerHz} Hz room lights: frames will pulse and band. Use 1/100 indoors"
        val flicker = if (t.flickerHz > 0) "${t.flickerHz} Hz" else null
        val daylightManual = t.plan.mode == LightMode.MANUAL && t.plan.shutter.periods == 0
        if (t.flickerHz > 0 && t.manualExposure && !daylightManual && !ExposureMath.flickerSafe(t.exposureNs, t.flickerHz))
            notes += "The lights flicker at $flicker and the scene is too bright for ${shutterText((1e9 / (2.0 * t.flickerHz)).toLong())}: frames may pulse in brightness"
        val actualNs = resExp ?: if (t.manualExposure) t.exposureNs else metered.get(CaptureResult.SENSOR_EXPOSURE_TIME) ?: 0L
        val actualIso = resIso ?: if (t.manualExposure) t.iso else metered.get(CaptureResult.SENSOR_SENSITIVITY) ?: 0
        return LockInfo(controls, notes, actualNs, actualIso, t.manualExposure, t.underexposed, t.focusDiopters, flicker, t.flickerDetected, t.plan, t.room)
    }

    private fun shutterText(ns: Long?) = if (ns == null || ns <= 0) "?" else "1/${(1e9 / ns).roundToInt()} s"
    private fun shutter(ns: Long?, iso: Int?) =
        if (ns == null || ns <= 0) "" else "1/${(1e9 / ns).roundToInt()}" + if (iso != null) " · ISO $iso" else ""

    // ================================================================ recording

    private fun startRecording(clipName: String) {
        if (recording) return
        val s = VideoFileSink(context, clipName)
        val part = try {
            s.newPart()
        } catch (e: Exception) {
            unlock()
            listener.onCameraError("Could not create the video file: ${e.message}")
            return
        }
        val rec = try {
            prepareRecorder(part.pfd.fileDescriptor, recorderSurface!!, highProfile = true)
        } catch (e: Exception) {
            try {
                prepareRecorder(part.pfd.fileDescriptor, recorderSurface!!, highProfile = false)
            } catch (e2: Exception) {
                s.finish(part)
                unlock()
                listener.onCameraError("The video encoder refused ${spec.summary}: ${e2.message}")
                return
            }
        }
        sink = s
        currentPart = part
        nextPart = null
        lastTimestamp = 0L
        try {
            session?.setRepeatingRequest(request(recording = true), resultCallback, cameraHandler)
            rec.start()
        } catch (e: Exception) {
            rec.release()
            s.finish(part)
            sink = null
            unlock()
            listener.onCameraError("Recording did not start: ${e.message}")
            return
        }
        recorder = rec
        recording = true
        listener.onRecordingStarted(SystemClock.elapsedRealtimeNanos())
    }

    private fun prepareRecorder(fd: FileDescriptor, surface: Surface, highProfile: Boolean): MediaRecorder {
        val r = if (Build.VERSION.SDK_INT >= 31) MediaRecorder(context) else @Suppress("DEPRECATION") MediaRecorder()
        try {
            r.setVideoSource(MediaRecorder.VideoSource.SURFACE)
            r.setOutputFormat(MediaRecorder.OutputFormat.MPEG_4)
            r.setOutputFile(fd)
            r.setVideoEncodingBitRate(spec.bitrate)
            r.setVideoFrameRate(spec.fps)
            r.setVideoSize(spec.width, spec.height)
            r.setVideoEncoder(if (spec.codec == VideoCodec.HEVC) MediaRecorder.VideoEncoder.HEVC else MediaRecorder.VideoEncoder.H264)
            if (highProfile && spec.codec == VideoCodec.H264)
                r.setVideoEncodingProfileLevel(MediaCodecInfo.CodecProfileLevel.AVCProfileHigh,
                    if (spec.width >= 3840) MediaCodecInfo.CodecProfileLevel.AVCLevel51 else MediaCodecInfo.CodecProfileLevel.AVCLevel41)
            r.setOrientationHint(orientationHint)
            r.setMaxFileSize(spec.maxFileBytes)
            r.setInputSurface(surface)
            r.setOnInfoListener { mr, what, _ -> cameraHandler.post { onRecorderInfo(mr, what) } }
            r.setOnErrorListener { mr, what, extra -> cameraHandler.post {
                if (mr === recorder) finishRecording("The recorder failed ($what/$extra)")
            } }
            r.prepare()
            return r
        } catch (e: Exception) {
            r.release()
            throw e
        }
    }

    private fun onRecorderInfo(mr: MediaRecorder, what: Int) {
        if (mr !== recorder) return
        val s = sink ?: return
        when (what) {
            MediaRecorder.MEDIA_RECORDER_INFO_MAX_FILESIZE_APPROACHING -> if (nextPart == null) {
                try {
                    val next = s.newPart()
                    mr.setNextOutputFile(next.pfd.fileDescriptor)
                    nextPart = next
                } catch (_: Exception) {
                    // Without a next file the recorder stops at the limit and the clip simply ends there.
                }
            }
            MediaRecorder.MEDIA_RECORDER_INFO_NEXT_OUTPUT_FILE_STARTED -> {
                currentPart?.let { s.finish(it) }
                currentPart = nextPart
                nextPart = null
            }
            MediaRecorder.MEDIA_RECORDER_INFO_MAX_FILESIZE_REACHED -> finishRecording("The file reached its size limit")
        }
    }

    fun stopRecording() = cameraHandler.post { finishRecording(null) }

    private fun finishRecording(problem: String?) {
        if (meter.active) {
            meter.cancel()
            unlock()
        }
        if (!recording) return
        recording = false
        var message = problem
        try {
            recorder?.stop()
        } catch (_: RuntimeException) {
            message = message ?: "The recorder stopped before it wrote any video"
        }
        recorder?.release()
        recorder = null
        val s = sink
        currentPart?.let { s?.finish(it) }
        nextPart?.let { s?.finish(it) }   // an unused next file is empty and is deleted
        currentPart = null
        nextPart = null
        unlock()
        listener.onRecordingFinished(s?.saved().orEmpty(), message)
        sink = null
    }

    private fun unlock() {
        lock = null
        try {
            if (session != null && device != null) session?.setRepeatingRequest(request(recording = false), resultCallback, cameraHandler)
        } catch (_: Exception) {
        }
    }

    /** Bytes in the file being written now, and which part it is. */
    fun progress(): Pair<Long, Int> = (sink?.bytes(currentPart) ?: 0L) to (currentPart?.index ?: 1)

    // ================================================================ lifecycle

    /**
     * Records at a new size from the next take: the session and the recorder surface are rebuilt for it. Ignored while
     * metering or recording (the setting is fixed for a take).
     */
    fun reconfigure(newSpec: CaptureSpec) = cameraHandler.post {
        if (recording || meter.active || newSpec == spec) return@post
        generation++
        runCatching { session?.close() }
        session = null
        runCatching { device?.close() }
        device = null
        reader?.close()
        reader = null
        opening = false
        lastResult = null
        liveExposureNs = 0L
        liveIso = 0
        recorderSurface?.release()       // its buffer size is fixed by the recorder it was primed with
        recorderSurface = null
        spec = newSpec
        if (wantOpen) lastTexture?.let { open(it) }
    }

    fun close() = cameraHandler.post {
        wantOpen = false
        generation++
        val wasMetering = meter.active
        finishRecording("The app went to the background")
        if (wasMetering) listener.onMeteringCancelled()
        runCatching { session?.close() }
        session = null
        runCatching { device?.close() }
        device = null
        reader?.close()
        reader = null
        opening = false
        lastResult = null
        liveExposureNs = 0L
        liveIso = 0
    }

    fun release() {
        close()
        cameraHandler.post {
            previewSurface?.release()
            previewSurface = null
            recorderSurface?.release()
            recorderSurface = null
            cameraThread.quitSafely()
            analysisThread.quitSafely()
        }
    }

    // ================================================================ helpers

    /**
     * A persistent input surface only gets its buffer size once a MediaRecorder has been prepared with it; preparing a
     * throwaway recorder lets the capture session include it from the start, so recording starts without a new session.
     */
    private fun primeRecorderSurface(surface: Surface) {
        val tmp = File(context.cacheDir, "prime.mp4")
        try {
            java.io.RandomAccessFile(tmp, "rw").use { file ->
                val r = if (Build.VERSION.SDK_INT >= 31) MediaRecorder(context) else @Suppress("DEPRECATION") MediaRecorder()
                try {
                    r.setVideoSource(MediaRecorder.VideoSource.SURFACE)
                    r.setOutputFormat(MediaRecorder.OutputFormat.MPEG_4)
                    r.setOutputFile(file.fd)
                    r.setVideoEncodingBitRate(spec.bitrate)
                    r.setVideoFrameRate(spec.fps)
                    r.setVideoSize(spec.width, spec.height)
                    r.setVideoEncoder(if (spec.codec == VideoCodec.HEVC) MediaRecorder.VideoEncoder.HEVC else MediaRecorder.VideoEncoder.H264)
                    r.setInputSurface(surface)
                    r.prepare()
                } finally {
                    r.release()
                }
            }
        } finally {
            tmp.delete()
        }
    }

    private fun pickFpsRange(ch: CameraCharacteristics): Range<Int> {
        val ranges = ch.get(CameraCharacteristics.CONTROL_AE_AVAILABLE_TARGET_FPS_RANGES) ?: return Range(spec.fps, spec.fps)
        return ranges.firstOrNull { it.lower == spec.fps && it.upper == spec.fps }
            ?: ranges.filter { it.upper == spec.fps }.maxByOrNull { it.lower }
            ?: Range(spec.fps, spec.fps)
    }

    /** A grayscale analysis stream ANALYSIS_MIN_WIDTH..ANALYSIS_MAX_WIDTH wide, 16:9 if the phone has one. */
    private fun analysisSize(ch: CameraCharacteristics): Size {
        val sizes = ch.get(CameraCharacteristics.SCALER_STREAM_CONFIGURATION_MAP)?.getOutputSizes(ImageFormat.YUV_420_888)
            ?: return Size(Rules.ANALYSIS_MAX_WIDTH, Rules.ANALYSIS_MAX_WIDTH * 9 / 16)
        val inRange = sizes.filter { it.width in Rules.ANALYSIS_MIN_WIDTH..Rules.ANALYSIS_MAX_WIDTH }
        return inRange.filter { it.width * 9 == it.height * 16 }.maxByOrNull { it.width }
            ?: inRange.maxByOrNull { it.width }
            ?: sizes.filter { it.width > Rules.ANALYSIS_MAX_WIDTH }.minByOrNull { it.width }   // downscaled in the analyser
            ?: Size(Rules.ANALYSIS_MAX_WIDTH, Rules.ANALYSIS_MAX_WIDTH * 9 / 16)
    }

    /** Rotation flag for the MP4 so the video plays upright in landscape (0 on most phones in this landscape-only app). */
    private fun orientationHint(ch: CameraCharacteristics): Int {
        val sensor = ch.get(CameraCharacteristics.SENSOR_ORIENTATION) ?: 90
        return (sensor - displayRotationDegrees() + 360) % 360
    }

    private fun displayRotationDegrees(): Int {
        val display = context.getSystemService(DisplayManager::class.java)?.getDisplay(Display.DEFAULT_DISPLAY)
        return when (display?.rotation ?: Surface.ROTATION_90) {
            Surface.ROTATION_0 -> 0
            Surface.ROTATION_90 -> 90
            Surface.ROTATION_180 -> 180
            else -> 270
        }
    }
}

private const val PREVIEW_WIDTH = 1920
private const val PREVIEW_HEIGHT = 1080
