package com.rpk.nammacapture.camera

import com.rpk.nammacapture.settings.Rules
import kotlin.math.exp
import kotlin.math.ln
import kotlin.math.max
import kotlin.math.min
import kotlin.math.pow

/** The exposure (shutter ns x ISO) that suits the whole room, and why. */
data class RoomExposure(
    val light: Double,
    /** What the room would get without protecting its bright side. */
    val baseLight: Double,
    /** Directions seen in the light check, out of Rules.SECTORS. */
    val directions: Int,
    /** Stops darker than [baseLight], to keep detail in windows and lamps. */
    val stopsDown: Double,
    /** Median brightness (0-255) expected over the directions seen. */
    val expectedLuma: Double,
    /** Stops by which the brightest direction still exceeds this exposure: above ~0.3, a window will wash out. */
    val stopsOver: Double,
)

/**
 * One exposure for a whole room. The video is filmed with a single locked exposure, so it has to suit every direction:
 * metering only the first view locked take R09 for the dark side of a room, and 4-9% of every frame towards the window
 * came out pure white. Here the walker turns once around while auto exposure runs; each analysed frame says, for its
 * compass direction, how bright the scene is and how much light it takes before highlights clip. Pure Kotlin, unit tested.
 *
 * Brightness follows light^(1/GAMMA) in the phone's tone curve, as in the preview's brightness prediction.
 */
class RoomLight {
    private class View(var aim: Double, var limit: Double, var windowLimit: Double) // log2 of exposure ns x ISO

    private val views = arrayOfNulls<View>(Rules.SECTORS)

    @get:Synchronized
    val directions: Int get() = views.count { it != null }

    @Synchronized
    fun clear() = views.fill(null)

    /**
     * One preview frame facing [yawDeg]: its mean brightness, the brightness its brightest [Rules.HIGHLIGHT_SHARE] starts
     * at, and the exposure it was taken with.
     */
    @Synchronized
    fun add(yawDeg: Float, luma: Double, highlight: Int, exposureNs: Long, iso: Int,
            windowHighlight: Int = highlight) {
        if (exposureNs <= 0 || iso <= 0 || !yawDeg.isFinite() || !luma.isFinite() || luma < 2) return
        val light = log2(exposureNs.toDouble() * iso)
        // The light at which this view would average ROOM_LUMA.
        val aim = light + GAMMA * log2(Rules.ROOM_LUMA / luma)
        // The light at which its highlights start to clip. Already clipping: how far over is unknown, so assume some.
        val limit = if (highlight >= CLIP) light - Rules.CLIPPED_STOPS else light + GAMMA * log2(CLIP / max(highlight, 1).toDouble())
        // Bound any additional lift by the most restrictive observed view.
        // Once a window clips its real brightness is unknown. Keep the existing margin.
        val windowLimit = if (windowHighlight >= CLIP) light - Rules.CLIPPED_STOPS
            else light + GAMMA * log2((CLIP - 2.0) / max(windowHighlight, 1))
        val a = ((yawDeg % 360f) + 360f) % 360f
        val k = min(Rules.SECTORS - 1, (a / (360f / Rules.SECTORS)).toInt())
        val v = views[k]
        if (v == null) views[k] = View(aim, limit, windowLimit)
        else {
            v.aim += SMOOTH * (aim - v.aim)
            v.limit += SMOOTH * (limit - v.limit)
            v.windowLimit = min(v.windowLimit, windowLimit)
        }
    }

    /**
     * The exposure to lock. [metered] is what auto exposure asked for on the starting view: the base until enough of the
     * room has been seen. A full sweep can lift a dim direction while leaving room for broad highlights.
     */
    @Synchronized
    fun choose(metered: Double): RoomExposure? {
        val seen = views.filterNotNull()
        if (seen.isEmpty() || metered <= 0) return null
        val aims = seen.map { it.aim }.sorted()
        val enough = seen.size >= Rules.LIGHT_CHECK_DIRECTIONS
        val middle = aims[aims.size / 2]
        val base = if (enough) middle else log2(metered)
        val limit = seen.minOf { it.limit }
        val roomFloor = (if (enough) middle else aims.last()) + GAMMA * log2(Rules.ROOM_LUMA_MIN / Rules.ROOM_LUMA)
        val darkestFloor = aims.last() + GAMMA * log2(Rules.DARKEST_LUMA_MIN / Rules.ROOM_LUMA)
        val floor = min(base, max(roomFloor, darkestFloor))
        val protected = min(base, limit).coerceAtLeast(floor)
        val darkTarget = aims.last() + GAMMA * log2(Rules.DARK_SIDE_TARGET / Rules.ROOM_LUMA)
        val safeLift = min(darkTarget, seen.minOf { it.windowLimit })
        val chosen = if (enough) max(protected, safeLift) else protected
        return RoomExposure(
            light = 2.0.pow(chosen), baseLight = 2.0.pow(base), directions = seen.size, stopsDown = max(0.0, base - chosen),
            expectedLuma = min(255.0, Rules.ROOM_LUMA * 2.0.pow((chosen - middle) / GAMMA)), stopsOver = max(0.0, chosen - limit),
        )
    }

    private fun log2(x: Double) = ln(x) / ln(2.0)

    private companion object {
        const val GAMMA = 2.2
        const val CLIP = 250
        val SMOOTH = 1 - exp(-0.25)
    }
}
