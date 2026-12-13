package com.rpk.nammacapture.camera

/** Camera thread only. Each Record tap owns its metering and delayed lock callback,
 * even if the camera closes and reopens on the same clip name. */
internal class StartMeter {
    class Take(val clip: String, val startedMs: Long)
    private var current: Take? = null
    val active get() = current != null

    fun begin(clip: String, now: Long, ready: Boolean, error: (String) -> Unit): Take? {
        if (active) return null
        if (!ready) {
            error("Camera unavailable. Try again.")
            return null
        }
        return Take(clip, now).also { current = it }
    }

    fun owns(take: Take) = current === take
    fun cancel() { current = null }

    fun complete(take: Take): Boolean {
        if (!owns(take)) return false
        cancel()
        return true
    }
}
