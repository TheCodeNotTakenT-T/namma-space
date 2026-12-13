package com.rpk.nammacapture.sensors

import android.content.Context
import android.hardware.Sensor
import android.hardware.SensorEvent
import android.hardware.SensorEventListener
import android.hardware.SensorManager
import android.os.Handler
import android.os.HandlerThread
import com.rpk.nammacapture.settings.Rules
import kotlin.math.asin
import kotlin.math.atan2
import kotlin.math.cos
import kotlin.math.exp
import kotlin.math.hypot
import kotlin.math.max
import kotlin.math.sin
import kotlin.math.sqrt

/** How the phone is held and moving right now. Angles in degrees; height in metres relative to eye level (NaN: unknown). */
data class MotionSnapshot(
    val yawDeg: Float = 0f,
    val pitchDeg: Float = 0f,
    val rollDeg: Float = 0f,
    /** Gyroscope angular rate, smoothed over ~0.25 s (degrees per second). */
    val turnDegS: Float = 0f,
    val shakeDegS: Float = 0f,
    val heightM: Float = Float.NaN,
    /** Where [heightM] comes from: the barometer (since "Calibrate"), or estimated from the accelerometer (short-term only). */
    val heightEstimated: Boolean = false,
    /** Vertical bounce of the phone (m/s^2 RMS over ~2 s). */
    val bounceMs2: Float = 0f,
    /** Rough path from steps and heading (metres, start at 0,0). */
    val pathX: Float = 0f,
    val pathY: Float = 0f,
    val steps: Int = 0,
    /** Steps from the phone's own pedometer chip (TYPE_STEP_DETECTOR), when present and allowed. */
    val hwSteps: Int = 0,
    val hwStepsAvailable: Boolean = false,
    val orientationKnown: Boolean = false,
    val gyroKnown: Boolean = false,
    val calibrated: Boolean = false,
    val yawRaw: Float = 0f,
)

/**
 * Phone sensors only (ARCore is never needed):
 * - game rotation vector: where the camera points (yaw relative to the start, pitch, roll from level in landscape);
 * - gyroscope: angular rate (turning speed) and hand shake;
 * - barometer, when there is one: height relative to the eye level set with "Calibrate" (~0.12 hPa per metre);
 * - linear acceleration: vertical bounce, and steps, which with the heading give a rough walked path.
 */
class MotionTracker(context: Context) : SensorEventListener {
    private val manager = context.getSystemService(SensorManager::class.java)
    private val rotationSensor = manager.getDefaultSensor(Sensor.TYPE_GAME_ROTATION_VECTOR)
        ?: manager.getDefaultSensor(Sensor.TYPE_ROTATION_VECTOR)
    private val gyro = manager.getDefaultSensor(Sensor.TYPE_GYROSCOPE)
    private val barometer = manager.getDefaultSensor(Sensor.TYPE_PRESSURE)
    private val linear = manager.getDefaultSensor(Sensor.TYPE_LINEAR_ACCELERATION)
    private val stepDetector = manager.getDefaultSensor(Sensor.TYPE_STEP_DETECTOR)
    private val appContext = context.applicationContext
    private val stepCounter = manager.getDefaultSensor(Sensor.TYPE_STEP_COUNTER)
    @Volatile private var stepDetectorOn = false
    private var detectorSteps = 0
    private var counterZero = Float.NaN     // the chip's count since boot, when this take began
    private var counterNow = Float.NaN
    private val hwSteps: Int get() = max(detectorSteps, if (counterZero.isNaN()) 0 else (counterNow - counterZero).toInt())
    val hasBarometer: Boolean get() = barometer != null

    @Volatile private var thread: HandlerThread? = null
    @Volatile private var handler: Handler? = null
    @Volatile var snapshot = MotionSnapshot()
        private set

    private val r = FloatArray(9)
    private var rawYaw = 0f
    private var yawZero = Float.NaN
    private var pitch = 0f
    private var roll = 0f
    private var orientationKnown = false

    private var lastGyroNs = 0L
    private val smooth = FloatArray(3)
    private var turn = 0f
    private var shakeSq = 0f

    private var pressure = Float.NaN
    private var lastPressureNs = 0L
    @Volatile private var pressureZero = Float.NaN

    private var lastLinearNs = 0L
    private var vertical = 0f          // smoothed vertical acceleration
    private var bounceSq = 0f
    private var lastStepNs = 0L
    private var rising = false
    private var verticalSq = 0f
    private var lastPeakNs = 0L
    private var rhythm = 0              // peaks in a row at a walking rhythm
    private var pendingX = 0f           // steps not yet credited until the rhythm is confirmed
    private var pendingY = 0f
    private var pendingSteps = 0
    private var steps = 0
    private var px = 0f
    private var py = 0f
    private var vVel = 0f              // estimated vertical velocity (no barometer)
    private var vPos = 0f              // estimated vertical displacement, leaky so it cannot drift

    fun start() {
        if (thread != null) return
        orientationKnown = false
        snapshot = MotionSnapshot()
        val t = HandlerThread("namma-sensors").apply { start() }
        thread = t
        val handler = Handler(t.looper).also { this.handler = it }
        rotationSensor?.let { manager.registerListener(this, it, SensorManager.SENSOR_DELAY_GAME, handler) }
        gyro?.let { manager.registerListener(this, it, SensorManager.SENSOR_DELAY_GAME, handler) }
        barometer?.let { manager.registerListener(this, it, SensorManager.SENSOR_DELAY_UI, handler) }
        linear?.let { manager.registerListener(this, it, SensorManager.SENSOR_DELAY_GAME, handler) }
        enableStepDetector()
    }

    /**
     * The pedometer chip, once the Physical activity permission is granted (it can be granted while running). The 11 Dec
     * takes showed a vertical RMS of only 0.1-0.16 m/s^2 from the accelerometer while walking gently: too little for any
     * peak counting, while pedometer chips are tuned for a phone carried in the hand.
     */
    fun enableStepDetector() {
        val h = handler ?: return
        if (stepDetectorOn) return
        val granted = androidx.core.content.ContextCompat.checkSelfPermission(appContext, android.Manifest.permission.ACTIVITY_RECOGNITION) ==
            android.content.pm.PackageManager.PERMISSION_GRANTED
        if (!granted) return
        // Two faces of the same chip: the per-step event stayed silent through a whole take (R09), the running count may not.
        stepDetectorOn = listOfNotNull(stepDetector, stepCounter)
            .map { manager.registerListener(this, it, SensorManager.SENSOR_DELAY_UI, h) }.any { it }
    }

    fun stop() {
        manager.unregisterListener(this)
        stepDetectorOn = false
        thread?.quitSafely()
        thread = null
        handler = null
        lastGyroNs = 0L
        lastPressureNs = 0L
        lastLinearNs = 0L
    }

    /** "Calibrate": the phone is at eye level now; heights are measured from here. */
    fun calibrateEyeLevel() {
        pressureZero = pressure
        publish()
    }

    /** Recording starts: the current direction becomes "ahead" and the path starts here. */
    fun startTake() {
        // On the sensor thread, which owns these fields (a reset from the main thread could be lost mid-update).
        val h = handler
        if (h != null && Thread.currentThread() !== thread) {
            h.post { startTake() }
            return
        }
        yawZero = rawYaw
        steps = 0
        detectorSteps = 0
        counterZero = counterNow
        px = 0f
        py = 0f
        rhythm = 0
        pendingSteps = 0
        pendingX = 0f
        pendingY = 0f
        lastPeakNs = 0L
        vVel = 0f
        vPos = 0f
        publish()
    }

    /** A new clip needs a new eye-level calibration (a new floor, a different person). */
    fun clearCalibration() {
        pressureZero = Float.NaN
        publish()
    }

    override fun onSensorChanged(event: SensorEvent) {
        when (event.sensor.type) {
            Sensor.TYPE_STEP_DETECTOR -> detectorSteps++
            Sensor.TYPE_STEP_COUNTER -> {
                counterNow = event.values[0]
                if (counterZero.isNaN()) counterZero = counterNow
            }
            Sensor.TYPE_GAME_ROTATION_VECTOR, Sensor.TYPE_ROTATION_VECTOR -> {
                SensorManager.getRotationMatrixFromVector(r, event.values)
                // The back camera looks along the device's -Z axis; world Z points up.
                val fx = -r[2]
                val fy = -r[5]
                val fz = -r[8]
                pitch = Math.toDegrees(asin(fz.coerceIn(-1f, 1f).toDouble())).toFloat()
                rawYaw = Math.toDegrees(atan2(fx.toDouble(), fy.toDouble())).toFloat()
                // Held in landscape the long edge (device Y axis) runs left-right: level when it is horizontal.
                roll = Math.toDegrees(asin(r[7].coerceIn(-1f, 1f).toDouble())).toFloat()
                orientationKnown = true
            }
            Sensor.TYPE_GYROSCOPE -> {
                val x = Math.toDegrees(event.values[0].toDouble()).toFloat()
                val y = Math.toDegrees(event.values[1].toDouble()).toFloat()
                val z = Math.toDegrees(event.values[2].toDouble()).toFloat()
                val dt = if (lastGyroNs == 0L) 0.02f else ((event.timestamp - lastGyroNs) / 1e9f).coerceIn(0.001f, 0.2f)
                lastGyroNs = event.timestamp
                val a = 1f - exp(-dt / 0.25f)
                smooth[0] += a * (x - smooth[0])
                smooth[1] += a * (y - smooth[1])
                smooth[2] += a * (z - smooth[2])
                turn = sqrt(smooth[0] * smooth[0] + smooth[1] * smooth[1] + smooth[2] * smooth[2])
                val jx = x - smooth[0]
                val jy = y - smooth[1]
                val jz = z - smooth[2]
                shakeSq += (1f - exp(-dt / 0.5f)) * (jx * jx + jy * jy + jz * jz - shakeSq)
            }
            Sensor.TYPE_PRESSURE -> {
                val p = event.values[0]
                if (pressure.isNaN()) pressure = p
                else {
                    val dt = if (lastPressureNs == 0L) 0.1f else ((event.timestamp - lastPressureNs) / 1e9f).coerceIn(0.01f, 1f)
                    pressure += (1f - exp(-dt / 1.5f)) * (p - pressure)
                }
                lastPressureNs = event.timestamp
            }
            Sensor.TYPE_LINEAR_ACCELERATION -> {
                if (!orientationKnown) return
                val dt = if (lastLinearNs == 0L) 0.02f else ((event.timestamp - lastLinearNs) / 1e9f).coerceIn(0.001f, 0.2f)
                lastLinearNs = event.timestamp
                // World-vertical component (row 2 of the rotation matrix).
                val v = r[6] * event.values[0] + r[7] * event.values[1] + r[8] * event.values[2]
                vertical += (1f - exp(-dt / 0.08f)) * (v - vertical)
                verticalSq += (1f - exp(-dt / 2f)) * (vertical * vertical - verticalSq)
                bounceSq += (1f - exp(-dt / 2f)) * (v * v - bounceSq)
                if (barometer == null) {
                    vVel = (vVel + v * dt) * exp(-dt / Rules.HEIGHT_EST_VELOCITY_LEAK_S.toFloat())
                    vPos = (vPos + vVel * dt) * exp(-dt / Rules.HEIGHT_EST_POSITION_LEAK_S.toFloat())
                }
                detectStep(event.timestamp)
            }
        }
        publish()
    }

    /**
     * A step is a vertical-acceleration peak above an adaptive threshold followed by a dip below zero; each moves the
     * path one step along the heading. Steps are credited once STEP_RHYTHM peaks in a row came at a walking rhythm.
     */
    private fun detectStep(ns: Long) {
        // The RMS of the same smoothed signal the peaks are read from (a sine peaks at 1.41x its RMS).
        val threshold = max(Rules.STEP_PEAK_MS2.toFloat(), Rules.STEP_PEAK_RMS.toFloat() * sqrt(verticalSq))
        if (!rising && vertical > threshold) {
            rising = true
        } else if (rising && vertical < 0f) {
            rising = false
            val gap = (ns - lastPeakNs) / 1e9
            if (lastPeakNs != 0L && gap < Rules.STEP_MIN_INTERVAL_S) return   // the same footfall
            lastPeakNs = ns
            if (gap > Rules.STEP_MAX_INTERVAL_S) {
                rhythm = 1
                pendingSteps = 0
                pendingX = 0f
                pendingY = 0f
            } else rhythm++
            val heading = Math.toRadians(yawRelative().toDouble())
            pendingX += (Rules.STEP_LENGTH_M * sin(heading)).toFloat()
            pendingY += (Rules.STEP_LENGTH_M * cos(heading)).toFloat()
            pendingSteps++
            if (rhythm >= Rules.STEP_RHYTHM) {
                lastStepNs = ns
                steps += pendingSteps
                px += pendingX
                py += pendingY
                pendingSteps = 0
                pendingX = 0f
                pendingY = 0f
            }
        }
    }

    private fun yawRelative(): Float {
        var yaw = if (yawZero.isNaN()) rawYaw else rawYaw - yawZero
        while (yaw >= 180f) yaw -= 360f
        while (yaw < -180f) yaw += 360f
        return yaw
    }

    private fun publish() {
        val zero = pressureZero
        val height = when {
            barometer == null -> if (orientationKnown && lastLinearNs != 0L) vPos else Float.NaN
            pressure.isNaN() || zero.isNaN() -> Float.NaN
            else -> (zero - pressure) * 8.3f
        }
        snapshot = MotionSnapshot(
            yawDeg = yawRelative(), pitchDeg = pitch, rollDeg = roll, turnDegS = turn, shakeDegS = sqrt(shakeSq),
            heightM = height, heightEstimated = barometer == null, bounceMs2 = sqrt(bounceSq), pathX = px, pathY = py, steps = steps,
            hwSteps = hwSteps, hwStepsAvailable = stepDetectorOn,
            orientationKnown = orientationKnown, gyroKnown = gyro != null && lastGyroNs != 0L,
            calibrated = !zero.isNaN() || barometer == null,
            yawRaw = rawYaw,
        )
    }

    fun distanceFromStart(): Float = hypot(px, py)

    override fun onAccuracyChanged(sensor: Sensor, accuracy: Int) = Unit
}
