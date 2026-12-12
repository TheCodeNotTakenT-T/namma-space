package com.rpk.nammacapture.camera

import com.rpk.nammacapture.settings.ExposurePlan
import com.rpk.nammacapture.settings.LightMode
import kotlin.math.abs
import kotlin.math.floor
import kotlin.math.max
import kotlin.math.min
import kotlin.math.roundToLong

/** The manual exposure chosen for a take. */
data class Exposure(val exposureNs: Long, val iso: Int, val underexposed: Boolean, val overexposed: Boolean = false)

/**
 * Pure exposure arithmetic (no Android types, so it is unit tested): from what auto exposure metered, the flicker of the
 * lights and the walker's Light setting, pick the shutter and ISO to lock.
 *
 * Shutters are whole flicker periods under mains light (1/100 s or 1/50 s at 50 Hz) so frames neither pulse nor band;
 * in steady light (daylight, flicker 0) 1/250 s is preferred and longer shutters stay within the same ceilings.
 */
object ExposureMath {
    fun choose(
        meteredNs: Long,
        meteredIso: Int,
        flickerHz: Int,
        plan: ExposurePlan,
        defaultPeriodNs: Long,
        preferredNs: Long,
        expMin: Long,
        expMax: Long,
        isoMin: Int,
        isoMax: Int,
        /** The brightness to aim for (exposure x ISO): what was metered, or what the room light check chose. */
        light: Double = meteredNs.toDouble() * meteredIso,
    ): Exposure {
        val period = if (flickerHz > 0) 1e9 / (2.0 * flickerHz) else defaultPeriodNs.toDouble()
        // Whole periods the sensor can actually expose: never clamp to an in-between shutter, which would band.
        fun periodsThatFit(wanted: Int) = wanted.coerceAtMost(floor(expMax / period).toInt()).coerceAtLeast(1)

        if (plan.mode == LightMode.MANUAL) {
            val e = (if (plan.shutter.periods == 0) preferredNs.toDouble() else periodsThatFit(plan.shutter.periods) * period)
                .coerceIn(expMin.toDouble(), expMax.toDouble())
            val iso = plan.iso.coerceIn(isoMin, isoMax)
            val gathered = e * iso
            return Exposure(e.roundToLong(), iso, underexposed = gathered < 0.8 * light, overexposed = gathered > 2.0 * light)
        }

        val capIso = max(isoMin, min(plan.mode.maxIso, isoMax))
        val maxK = periodsThatFit(plan.mode.maxPeriods)
        val longest = min(plan.mode.maxPeriods * period, expMax.toDouble())
        var e = if (flickerHz > 0) {
            // One flicker period; a second only when the mode allows it and one period at the ISO ceiling is too dark.
            var k = 1
            while (k < maxK && light / (k * period) > capIso) k++
            val s = k * period
            if (light / s < isoMin) light / isoMin else s         // so bright that even the lowest ISO overexposes
        } else {
            var s = preferredNs.toDouble()
            if (light / s > capIso) s = light / capIso
            if (light / s < isoMin) s = light / isoMin
            s
        }
        e = e.coerceIn(expMin.toDouble(), longest.coerceAtLeast(expMin.toDouble()))
        val iso = (light / e).roundToLong().toInt().coerceIn(isoMin, capIso)
        return Exposure(e.roundToLong(), iso, underexposed = e * iso < 0.8 * light)
    }

    /**
     * Mains frequency to match when the camera's own flicker statistics say nothing. Under 8 ms metered means bright,
     * steady light (daylight): 0, nothing to match. Otherwise the local mains frequency, never a guess from the metered
     * exposure: under flicker-free lamps auto exposure picks any shutter (R01, 11 Dec: 1/60 s, read as 60 Hz in India),
     * and in a dim room it stops at the 1/30 s frame cap (4 x 8.33 ms). Matching 50 Hz costs nothing under flicker-free
     * light, while a wrong 60 Hz guess bands under real 50 Hz tubes.
     */
    fun inferMains(meteredNs: Long, defaultHz: Int): Int = if (meteredNs < 8_000_000L) 0 else defaultHz

    /**
     * The mains frequency of a country (ISO code), null when unknown or when it has both. The test phone's flicker
     * statistics are not reliable (takes locked for 60 Hz in India), and a wrong match bands under real tube lights.
     */
    fun mainsOf(country: String?): Int? = when (val c = country.orEmpty().lowercase()) {
        "" , "jp" -> null
        else -> if (c in SIXTY_HERTZ) 60 else 50
    }

    private val SIXTY_HERTZ = setOf("us", "ca", "mx", "br", "co", "ve", "pe", "ec", "gy", "sr", "gt", "hn", "sv", "ni", "cr",
        "pa", "do", "ht", "cu", "pr", "vi", "bs", "bz", "ky", "tt", "ag", "kn", "kr", "tw", "ph", "sa", "lr", "gu", "as", "mp", "pw", "fm", "mh")

    /** True when [exposureNs] is a whole number of flicker periods (or the light is steady): no pulsing, no bands. */
    fun flickerSafe(exposureNs: Long, flickerHz: Int): Boolean {
        if (flickerHz <= 0) return true
        val k = exposureNs / (1e9 / (2.0 * flickerHz))
        return k >= 0.98 && abs(k - k.roundToLong()) < 0.02
    }

    /** The most light a take can gather with this plan (ns x ISO), and whether it is exactly that (manual). */
    fun ceiling(plan: ExposurePlan, defaultPeriodNs: Long, preferredNs: Long, expMax: Long, isoMin: Int, isoMax: Int): Pair<Double, Boolean> {
        if (plan.mode == LightMode.MANUAL) {
            val e = min(if (plan.shutter.periods == 0) preferredNs else plan.shutter.periods * defaultPeriodNs, expMax)
            return e.toDouble() * plan.iso.coerceIn(isoMin, isoMax) to true
        }
        val e = min(plan.mode.maxPeriods * defaultPeriodNs, expMax)
        return e.toDouble() * max(isoMin, min(plan.mode.maxIso, isoMax)) to false
    }
}
