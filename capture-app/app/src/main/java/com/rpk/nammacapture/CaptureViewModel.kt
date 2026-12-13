package com.rpk.nammacapture

import android.app.Application
import android.content.Context
import android.graphics.Bitmap
import android.graphics.SurfaceTexture
import android.os.Environment
import android.os.PowerManager
import android.os.StatFs
import android.os.SystemClock
import android.telephony.TelephonyManager
import android.view.TextureView
import androidx.compose.ui.graphics.ImageBitmap
import androidx.compose.ui.graphics.asImageBitmap
import androidx.lifecycle.AndroidViewModel
import androidx.lifecycle.viewModelScope
import com.rpk.nammacapture.analysis.Brief
import com.rpk.nammacapture.analysis.FrameAnalyzer
import com.rpk.nammacapture.analysis.FrameMetrics
import com.rpk.nammacapture.analysis.LumaFrame
import com.rpk.nammacapture.camera.CameraController
import com.rpk.nammacapture.camera.CameraInfo
import com.rpk.nammacapture.camera.ExposureMath
import com.rpk.nammacapture.camera.LightSurvey
import com.rpk.nammacapture.camera.SurveyState
import com.rpk.nammacapture.camera.Phase
import com.rpk.nammacapture.settings.CaptureSpec
import com.rpk.nammacapture.settings.ExposurePlan
import com.rpk.nammacapture.settings.LightMode
import com.rpk.nammacapture.quality.WalkGuide
import com.rpk.nammacapture.settings.MANUAL_ISOS
import com.rpk.nammacapture.settings.ManualShutter
import com.rpk.nammacapture.settings.Resolution
import com.rpk.nammacapture.camera.FrameStatus
import com.rpk.nammacapture.camera.LockInfo
import com.rpk.nammacapture.camera.VideoFileSink
import com.rpk.nammacapture.quality.Assessment
import com.rpk.nammacapture.quality.retakeName
import com.rpk.nammacapture.quality.LiveState
import com.rpk.nammacapture.quality.LightRecord
import com.rpk.nammacapture.quality.QualityMonitor
import com.rpk.nammacapture.quality.ReportWriter
import com.rpk.nammacapture.settings.Rules
import com.rpk.nammacapture.storage.SharedFiles
import com.rpk.nammacapture.storage.TimelineWriter
import com.rpk.nammacapture.quality.withRecordingResult
import com.rpk.nammacapture.sensors.MotionTracker
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.isActive
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import java.lang.ref.WeakReference

data class CaptureOutcome(
    val clip: String,
    val assessment: Assessment,
    val files: List<VideoFileSink.SavedFile>,
    /** Download/NammaCapture/<clip>: the videos, the timeline and the report are all here. */
    val folder: String,
    val timelineName: String?,
    val timelineUri: android.net.Uri?,
    val timelineRows: Int,
    val reportName: String?,
)

/** Before a take: turn once around so one exposure suits the whole room, then face the starting view. */

data class UiState(
    val camera: CameraInfo? = null,
    val error: String? = null,
    val starting: Boolean = false,
    /** Metering a representative view before the locks: the time it started (elapsedRealtime), or 0. */
    val meteringSince: Long = 0L,
    val survey: SurveyState = SurveyState(),
    val recording: Boolean = false,
    val saving: Boolean = false,
    val lock: LockInfo? = null,
    val live: LiveState = LiveState(),
    val clipName: String = "R01_Room",
    val sideViews: Boolean = false,
    val bytes: Long = 0,
    val part: Int = 1,
    val freeMinutes: Long = 0,
    val freeBytes: Long = 0,
    /** Eye level set with "Calibrate" for this clip. */
    val calibrated: Boolean = false,
    val askCalibrate: Boolean = false,
    val askReturn: Boolean = false,
    val returning: Boolean = false,
    val ghost: ImageBitmap? = null,
    val outcome: CaptureOutcome? = null,
    /** Raw live numbers on screen while recording. */
    val debug: Boolean = false,
    val hasBarometer: Boolean = false,
    /** The Light setting and recording size for the next take (fixed while recording). */
    val plan: ExposurePlan = ExposurePlan(),
    val resolution: Resolution = Resolution.FHD,
    val showSettings: Boolean = false,
    /** The main lens records 4K: remembered while the camera reopens after a resolution change. */
    val supports4k: Boolean = false,
    /** A short message that a setting could not be used (4K refused by the phone, ...), or null. */
    val settingsNote: String? = null,
)

class CaptureViewModel(app: Application) : AndroidViewModel(app), CameraController.Listener {
    private val prefs = app.getSharedPreferences("namma_capture", Context.MODE_PRIVATE)
    private val savedResolution = enumOr(prefs.getString("resolution", null), Resolution.FHD)
    private val savedPlan = ExposurePlan(
        mode = LightMode.NORMAL, // never restore a fixed exposure silently
        shutter = enumOr(prefs.getString("manual_shutter", null), ManualShutter.ONE),
        iso = prefs.getInt("manual_iso", 1600).takeIf { it in MANUAL_ISOS } ?: 1600,
    )
    /** What is recorded now: follows the resolution setting. */
    val spec: CaptureSpec get() = controller.spec
    private val motion = MotionTracker(app)
    private val monitor = QualityMonitor(motion.hasBarometer)
    private val analyzer = FrameAnalyzer()
    private val survey = LightSurvey()
    private val controller = CameraController(app, baseSpec(app).with(savedResolution), this).also {
        it.plan = savedPlan
        it.roomExposure = survey::exposure
    }

    private val _state = MutableStateFlow(
        UiState(clipName = suggestedClip(), freeMinutes = freeMinutes(), freeBytes = freeBytes(),
            debug = prefs.getBoolean("debug", false), hasBarometer = motion.hasBarometer,
            plan = savedPlan, resolution = savedResolution)
    )
    val state: StateFlow<UiState> = _state.asStateFlow()


    private var texture: SurfaceTexture? = null
    private var previewView: WeakReference<TextureView>? = null
    private var foreground = false
    private var grabber: Job? = null
    private var loopRef: Brief.Descriptors? = null
    private var lastLoopCheck = 0.0
    private var clip = ""
    private var startedAtMs = 0L
    private var dropped = 0
    @Volatile private var timeline: TimelineWriter? = null
    @Volatile private var recordStartNs = 0L

    private val power = app.getSystemService(PowerManager::class.java)
    private val thermalListener = PowerManager.OnThermalStatusChangedListener { monitor.setThermal(it) }

    init {
        monitor.dimChosen = savedPlan.dimChosen
        power?.let {
            monitor.setThermal(it.currentThermalStatus)
            it.addThermalStatusListener(app.mainExecutor, thermalListener)
        }
        viewModelScope.launch {
            while (isActive) {
                if (_state.value.survey.checking) {
                    survey.tick(SystemClock.elapsedRealtime())
                    syncSurvey()
                }
                val live = monitor.live
                val (bytes, part) = if (controller.recording) controller.progress() else 0L to 1
                monitor.setFileBytes(bytes)
                _state.update { it.copy(live = live, bytes = bytes, part = part) }
                delay(100)
            }
        }
    }

    // ------------------------------------------------------------------ lifecycle

    fun attachPreview(view: TextureView, surface: SurfaceTexture) {
        previewView = WeakReference(view)
        texture = surface
        if (foreground) controller.open(surface)
    }

    fun detachPreview() {
        texture = null
        cancelLightCheck()
        grabber?.cancel()
        controller.close()
    }

    fun onForeground() {
        foreground = true
        motion.start()
        _state.update { it.copy(freeMinutes = freeMinutes(), freeBytes = freeBytes()) }
        texture?.let { controller.open(it) }
    }

    fun onBackground() {
        foreground = false
        cancelLightCheck()
        grabber?.cancel()
        controller.close()   // a recording in progress is finished and judged
        motion.stop()
    }

    fun retryCamera() {
        _state.update { it.copy(error = null) }
        controller.close()
        texture?.let { controller.open(it) }
    }

    override fun onCleared() {
        power?.removeThermalStatusListener(thermalListener)
        grabber?.cancel()
        controller.release()
        motion.stop()
    }

    // ------------------------------------------------------------------ user actions

    /** The Physical activity prompt is shown once, ever. */
    fun shouldAskStepPermission(): Boolean {
        if (prefs.getBoolean("asked_steps", false)) return false
        prefs.edit().putBoolean("asked_steps", true).apply()
        return true
    }

    fun onStepPermission() = motion.enableStepDetector()

    fun setClipName(name: String) = _state.update { it.copy(clipName = name.take(60)) }

    // ------------------------------------------------------------------ settings (between takes only)

    fun openSettings() { if (!busy()) _state.update { it.copy(showSettings = true, settingsNote = null) } }

    fun closeSettings() = _state.update { it.copy(showSettings = false) }

    fun setSideViews(enabled: Boolean) {
        if (!busy()) _state.update { it.copy(sideViews = enabled) }
    }

    fun setPlan(plan: ExposurePlan) {
        if (busy()) return
        controller.plan = plan
        monitor.dimChosen = plan.dimChosen
        refreshLightCeiling()
        prefs.edit().remove("light_mode").putString("manual_shutter", plan.shutter.name)
            .putInt("manual_iso", plan.iso).apply()
        _state.update { it.copy(plan = plan) }
    }

    fun setResolution(r: Resolution) {
        if (busy() || r == _state.value.resolution) return
        if (r == Resolution.UHD && !_state.value.supports4k) {
            _state.update { it.copy(settingsNote = "This phone's main lens does not record 4K at 30 fps.") }
            return
        }
        prefs.edit().putString("resolution", r.name).apply()
        _state.update { it.copy(resolution = r, settingsNote = null, camera = null) }
        controller.reconfigure(baseSpec(getApplication()).with(r))
        _state.update { it.copy(freeMinutes = freeBytes() / (r.bitrate / 8L) / 60) }
    }

    /** A take is under way, or the camera is (re)opening: settings wait. */
    private fun busy() = _state.value.let {
        it.recording || it.starting || it.saving || it.meteringSince > 0L || it.survey.checking || (it.camera == null && it.error == null)
    }

    private fun refreshLightCeiling() {
        val (ceiling, exact) = controller.lightCeiling()
        monitor.lightCeiling = ceiling
        monitor.lightExact = exact
    }

    /** "Calibrate": the phone is at eye level now. */
    fun calibrate() {
        motion.calibrateEyeLevel()
        _state.update { it.copy(calibrated = true) }
    }

    fun calibrateAndStart() {
        calibrate()
        _state.update { it.copy(askCalibrate = false) }
        startRecording()
    }

    fun dismissCalibrate() = _state.update { it.copy(askCalibrate = false) }

    fun startRecording() {
        val s = _state.value
        if (busy() || s.camera == null || s.error != null || s.outcome != null) return
        val free = freeBytes()
        if (free < spec.minFreeBytes) {
            _state.update {
                it.copy(error = "Only %.1f GB free. Recording needs at least %.0f GB: free some space first."
                    .format(free / 1e9, spec.minFreeBytes / 1e9), freeMinutes = freeMinutes(), freeBytes = free)
            }
            return
        }
        if (!s.calibrated && s.hasBarometer) {
            _state.update { it.copy(askCalibrate = true) }
            return
        }
        survey.start(s.plan.mode, controller.lightCeiling().first > 0, SystemClock.elapsedRealtime())
        _state.update { it.copy(survey = survey.state, error = null, lock = null, settingsNote = null) }
    }

    private fun syncSurvey() = _state.update { it.copy(survey = survey.state) }

    fun skipCheck() {
        survey.skip()
        syncSurvey()
    }

    fun cancelLightCheck() {
        if (!_state.value.survey.checking) return
        survey.cancel()
        syncSurvey()
    }

    fun useNormal() {
        val rerun = _state.value.survey.checking
        cancelLightCheck()
        setPlan(_state.value.plan.copy(mode = LightMode.NORMAL))
        if (rerun) startRecording()
    }

    /** Only the explicit button on the ready screen calls this. */
    fun confirmStart() {
        val s = _state.value
        if (!foreground || s.recording || s.starting || s.camera == null || s.error != null ||
            s.survey.phase != Phase.READY || !survey.confirm()) return
        clip = WalkGuide.clipName(sanitize(s.clipName), s.sideViews)
        analyzer.reset()
        loopRef = null
        lastLoopCheck = 0.0
        dropped = 0
        motion.startTake()
        _state.update {
            it.copy(survey = survey.state, starting = true, meteringSince = SystemClock.elapsedRealtime(), clipName = clip, ghost = null,
                returning = false, askReturn = false, error = null, lock = null)
        }
        controller.meterThenRecord(clip)
    }

    /** Stop pressed: if the loop is still open, offer to walk back to the start first. */
    fun requestStop() {
        if (!_state.value.recording) return
        if (monitor.loopClosed || _state.value.returning || _state.value.ghost == null) stopNow()
        else _state.update { it.copy(askReturn = true) }
    }

    fun guideBack() {
        monitor.returning = true
        _state.update { it.copy(askReturn = false, returning = true) }
    }

    fun hideStart() {
        monitor.hideStart()
        _state.update { it.copy(returning = false, live = monitor.live) }
    }

    fun keepFilming() = _state.update { it.copy(askReturn = false) }

    fun stopNow() {
        _state.update { it.copy(askReturn = false, saving = true) }
        controller.stopRecording()
    }

    fun markDoorway() = monitor.markDoorway(SystemClock.elapsedRealtimeNanos())

    fun skipRecovery() = monitor.skipRecovery()

    fun newCapture() = _state.update {
        it.copy(outcome = null, clipName = suggestedClip(), sideViews = false, returning = false, ghost = null, freeMinutes = freeMinutes(), freeBytes = freeBytes(), lock = null)
    }

    fun keepAndRefilm() = _state.update { state ->
        val previous = state.outcome ?: return@update state
        state.copy(outcome = null, clipName = if (previous.files.isEmpty()) previous.clip else retakeName(previous.clip),
            returning = false, ghost = null, freeMinutes = freeMinutes(), freeBytes = freeBytes(), lock = null)
    }

    /** Explicit discard from the files list after confirmation. */
    fun discardAndRefilm() {
        val outcome = _state.value.outcome ?: return
        val resolver = getApplication<Application>().contentResolver
        outcome.files.forEach { runCatching { resolver.delete(it.uri, null, null) } }
        outcome.timelineUri?.let { runCatching { resolver.delete(it, null, null) } }
        _state.update { it.copy(outcome = null, clipName = outcome.clip, returning = false, ghost = null, freeMinutes = freeMinutes(), lock = null) }
    }

    // ------------------------------------------------------------------ camera callbacks

    override fun onCameraOpened(info: CameraInfo) {
        _state.update { it.copy(camera = info, error = null, supports4k = info.supports4k) }
        refreshLightCeiling()
        if (!info.analysisStream) startPreviewGrabber()
    }

    override fun onMeteringCancelled() = _state.update {
        it.copy(starting = false, survey = SurveyState(), meteringSince = 0L, lock = null, ghost = null)
    }

    override fun onCameraError(message: String) {
        // The phone refused 4K (no session, no lens, or the encoder): go back to 1080p by itself rather than leave the
        // walker with a dead camera. Other errors (camera in use, ...) are shown as they are.
        val s = _state.value
        val refused4k = message.contains("refused every") || message.startsWith("No main 1×") ||
            message.startsWith("The video encoder refused") || message.startsWith("Recording did not start")
        if (s.resolution == Resolution.UHD && refused4k && !s.recording) {
            prefs.edit().putString("resolution", Resolution.FHD.name).apply()
            _state.update {
                it.copy(resolution = Resolution.FHD, starting = false, survey = SurveyState(), meteringSince = 0L, camera = null, lock = null,
                    supports4k = false, settingsNote = "4K did not work on this phone: back to 1080p.")
            }
            controller.reconfigure(baseSpec(getApplication()).with(Resolution.FHD))
            return
        }
        _state.update { it.copy(error = message, starting = false, survey = SurveyState(), saving = false, meteringSince = 0L) }
    }

    override fun onLocked(lock: LockInfo) = _state.update { it.copy(lock = lock, meteringSince = 0L) }

    fun toggleDebug() {
        val on = !_state.value.debug
        prefs.edit().putBoolean("debug", on).apply()
        _state.update { it.copy(debug = on) }
    }

    override fun onRecordingStarted(startNanos: Long) {
        startedAtMs = System.currentTimeMillis()
        recordStartNs = startNanos
        timeline = runCatching { TimelineWriter(getApplication(), SharedFiles.folder(clip), clip) }.getOrNull()
        val s = _state.value
        monitor.start(startNanos, (s.camera?.hfovDeg ?: 70f).toDouble(), spec.warnFileBytes,
            s.lock?.manualExposure == true, s.sideViews)
        _state.update { it.copy(meteringSince = 0L) }
        _state.update { it.copy(starting = false, recording = true) }
    }

    override fun onFrameStatus(status: FrameStatus) {
        dropped += status.droppedFrames
        monitor.addFrameStatus(status.lockProblem, status.droppedFrames, SystemClock.elapsedRealtimeNanos())
    }

    override fun onRecordingFinished(files: List<VideoFileSink.SavedFile>, problem: String?) {
        val assessment = monitor.finish(SystemClock.elapsedRealtimeNanos(), dropped, extraCameraNotes())
            .withRecordingResult(saved = files.isNotEmpty(), interruption = problem)
        val s = _state.value
        val light = LightRecord(s.plan.mode, survey.state, s.lock?.exposureNs, s.lock?.iso, s.lock?.manualExposure)
        val tl = timeline
        timeline = null
        viewModelScope.launch {
            val (timelineName, rows) = withContext(Dispatchers.IO) {
                when {
                    tl == null -> null to 0
                    files.isEmpty() -> { tl.discard(); null to 0 }
                    else -> tl.close() to tl.rows
                }
            }
            val reportName = withContext(Dispatchers.IO) {
                runCatching {
                    ReportWriter.write(getApplication(), clip, startedAtMs, files, assessment, spec, s.camera, s.lock,
                        light, timelineName, rows)
                    ReportWriter.reportName(clip)
                }.getOrNull()
            }
            if (files.isNotEmpty()) bumpClipIndex(clip)
            motion.clearCalibration()
            val nextPlan = s.plan.nextTake()
            controller.plan = nextPlan
            monitor.dimChosen = nextPlan.dimChosen
            refreshLightCeiling()
            survey.cancel()
            _state.update {
                it.copy(
                    plan = nextPlan, survey = SurveyState(), recording = false, saving = false, starting = false, askReturn = false, returning = false, calibrated = false,
                    outcome = CaptureOutcome(clip, assessment, files, SharedFiles.folder(clip), timelineName,
                        tl?.uri?.takeIf { timelineName != null }, rows, reportName),
                )
            }
        }
    }

    override fun onAnalysisFrame(frame: LumaFrame) = process(frame)

    private fun process(frame: LumaFrame) {
        val metrics = analyzer.analyze(frame)
        // The frame's own timestamp when it shares the recording's clock: timeline times then match the video.
        val now = if (controller.realtimeTimestamps && frame.timestampNs > 0) frame.timestampNs else SystemClock.elapsedRealtimeNanos()
        val row = monitor.addFrame(metrics, motion.snapshot, now, controller.liveExposureNs, controller.liveIso,
            controller.liveFocusDiopters)
        if (row != null) timeline?.let { tl -> runCatching { tl.write(row.copy(droppedFrames = dropped), controller.progress().second) } }
        if (monitor.recording) loopWork(metrics, monitor.elapsed(now)) else if (_state.value.survey.checking) {
            survey.sample(SystemClock.elapsedRealtime(), motion.snapshot, metrics, controller.liveExposureNs, controller.liveIso)
            syncSurvey()
        }
    }

    /** Remembers the starting view, then keeps checking whether the walk has come back to it. */
    private fun loopWork(m: FrameMetrics, t: Double) {
        val ref = loopRef
        if (ref == null) {
            // Anchor the guide to the opening, never a newly textured wall halfway through the walk.
            if (t <= 0.0 || t > 2.0) return
            if (m.corners >= Rules.LOW_DETAIL) {
                val d = Brief.describe(m.small, m.smallWidth, m.smallHeight, m.keypoints)
                if (d.count >= 30) loopRef = d
            }
            if (loopRef != null || _state.value.ghost == null) {
                val ghost = ghostOf(m)
                _state.update { it.copy(ghost = ghost) }
            }
        } else if (t > 8 && t - lastLoopCheck >= 0.5) {
            lastLoopCheck = t
            monitor.loopEvidence(Brief.match(ref, Brief.describe(m.small, m.smallWidth, m.smallHeight, m.keypoints)), t)
        }
    }

    internal fun ghostOf(m: FrameMetrics): ImageBitmap {
        val px = IntArray(m.small.size) { i ->
            val v = m.small[i].toInt() and 0xFF
            (0xFF shl 24) or (v shl 16) or (v shl 8) or v
        }
        return Bitmap.createBitmap(px, m.smallWidth, m.smallHeight, Bitmap.Config.ARGB_8888).asImageBitmap()
    }

    /** Phones that refuse a third camera stream: analyse the on-screen preview instead (about 12 frames a second). */
    private fun startPreviewGrabber() {
        grabber?.cancel()
        grabber = viewModelScope.launch(Dispatchers.Main) {
            val w = Rules.ANALYSIS_MAX_WIDTH
            val h = w * 9 / 16
            val bitmap = Bitmap.createBitmap(w, h, Bitmap.Config.ARGB_8888)
            val pixels = IntArray(w * h)
            val luma = ByteArray(w * h)
            while (isActive) {
                val view = previewView?.get()
                if (view != null && view.isAvailable) {
                    view.getBitmap(bitmap)
                    val ts = SystemClock.elapsedRealtimeNanos()
                    withContext(Dispatchers.Default) {
                        bitmap.getPixels(pixels, 0, w, 0, 0, w, h)
                        for (i in pixels.indices) {
                            val p = pixels[i]
                            luma[i] = ((((p shr 16) and 0xFF) * 77 + ((p shr 8) and 0xFF) * 150 + (p and 0xFF) * 29) shr 8).toByte()
                        }
                        process(LumaFrame(w, h, luma, ts))
                    }
                }
                delay(70)
            }
        }
    }

    // ------------------------------------------------------------------ helpers

    private fun freeBytes(): Long = runCatching { StatFs(Environment.getExternalStorageDirectory().path).availableBytes }.getOrDefault(0L)

    private fun freeMinutes(): Long = freeBytes() / spec.bytesPerSecond / 60

    /** Camera notes that are not already shown next to their control on the verdict screen (flicker). */
    private fun extraCameraNotes(): List<String> {
        val lock = _state.value.lock ?: return emptyList()
        val shown = lock.controls.mapNotNull { it.note }.toSet()
        return lock.notes.filter { it !in shown }
    }

    private fun suggestedClip(): String = "R%02d_Room".format(prefs.getInt("next_index", 1))

    private fun bumpClipIndex(name: String) {
        val n = Regex("^R(\\d+)").find(name)?.groupValues?.get(1)?.toIntOrNull() ?: return
        if (n + 1 > prefs.getInt("next_index", 1)) prefs.edit().putInt("next_index", n + 1).apply()
    }

    private fun sanitize(name: String): String =
        name.trim().replace(Regex("[^A-Za-z0-9_-]+"), "_").trim('_').take(60).ifEmpty { suggestedClip() }
}

/** The recording settings, with the mains frequency of the country the phone is in (no permission needed). */
private fun baseSpec(app: Application): CaptureSpec {
    val phone = app.getSystemService(TelephonyManager::class.java)
    val country = runCatching { phone?.networkCountryIso?.ifEmpty { phone.simCountryIso } }.getOrNull()
    return ExposureMath.mainsOf(country)?.let { CaptureSpec(defaultMainsHz = it, mainsKnown = true) } ?: CaptureSpec()
}

private inline fun <reified E : Enum<E>> enumOr(name: String?, default: E): E =
    name?.let { n -> enumValues<E>().firstOrNull { it.name == n } } ?: default
