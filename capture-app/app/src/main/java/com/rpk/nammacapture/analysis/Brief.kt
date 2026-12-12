package com.rpk.nammacapture.analysis

import kotlin.math.abs
import kotlin.math.min
import kotlin.math.roundToInt

/**
 * BRIEF binary descriptors (Calonder et al. 2010; no patents, no library) on the 320-wide frame, used to recognise the
 * starting view when the walk comes back to it: that closes the loop, which lets the camera solve correct its drift.
 */
object Brief {
    private const val BITS = 256
    private const val HALF = 12            // 25x25 patch
    private const val MAX_POINTS = 200
    private const val MAX_DISTANCE = 64    // of 256 bits
    private const val RATIO = 0.8f

    /** Test pairs (dx1, dy1, dx2, dy2), Gaussian around the centre, fixed so descriptors compare across frames. */
    private val pairs: IntArray = java.util.Random(20261211L).let { rnd ->
        IntArray(BITS * 4) { (rnd.nextGaussian() * HALF / 2.5).roundToInt().coerceIn(-HALF, HALF) }
    }

    class Descriptors(val xs: FloatArray, val ys: FloatArray, val bits: LongArray) {
        val count: Int get() = xs.size
    }

    fun describe(img: ByteArray, w: Int, h: Int, keypoints: FloatArray): Descriptors {
        val blur = boxBlur(img, w, h)
        val xs = ArrayList<Float>()
        val ys = ArrayList<Float>()
        val bits = ArrayList<Long>()
        val border = HALF + 1
        var k = 0
        while (k + 1 < keypoints.size && xs.size < MAX_POINTS) {
            val x = keypoints[k].toInt()
            val y = keypoints[k + 1].toInt()
            k += 2
            if (x < border || y < border || x >= w - border || y >= h - border) continue
            val words = LongArray(BITS / 64)
            for (b in 0 until BITS) {
                val p = 4 * b
                val v1 = blur[(y + pairs[p + 1]) * w + x + pairs[p]]
                val v2 = blur[(y + pairs[p + 3]) * w + x + pairs[p + 2]]
                if (v1 < v2) words[b / 64] = words[b / 64] or (1L shl (b % 64))
            }
            xs += x.toFloat()
            ys += y.toFloat()
            words.forEach { bits += it }
        }
        return Descriptors(xs.toFloatArray(), ys.toFloatArray(), bits.toLongArray())
    }

    /**
     * Matches between two views that pass a ratio test both ways and agree on the overall image shift (a crude
     * geometric check: the same place seen again moves most points together). ~25+ means the same view.
     */
    fun match(a: Descriptors, b: Descriptors): Int {
        if (a.count < 10 || b.count < 10) return 0
        val ab = bestMatches(a, b)
        val ba = bestMatches(b, a)
        val dx = ArrayList<Float>()
        val dy = ArrayList<Float>()
        for (i in 0 until a.count) {
            val j = ab[i]
            if (j < 0 || ba[j] != i) continue
            dx += b.xs[j] - a.xs[i]
            dy += b.ys[j] - a.ys[i]
        }
        if (dx.size < 8) return dx.size
        val mx = dx.sorted()[dx.size / 2]
        val my = dy.sorted()[dy.size / 2]
        var agree = 0
        for (k in dx.indices) if (abs(dx[k] - mx) < 30f && abs(dy[k] - my) < 30f) agree++
        return agree
    }

    private fun bestMatches(a: Descriptors, b: Descriptors): IntArray {
        val words = BITS / 64
        return IntArray(a.count) { i ->
            var best = Int.MAX_VALUE
            var second = Int.MAX_VALUE
            var bestJ = -1
            for (j in 0 until b.count) {
                var d = 0
                for (w in 0 until words) d += java.lang.Long.bitCount(a.bits[i * words + w] xor b.bits[j * words + w])
                if (d < best) {
                    second = best
                    best = d
                    bestJ = j
                } else if (d < second) second = d
            }
            if (best <= MAX_DISTANCE && best < RATIO * second) bestJ else -1
        }
    }

    /** 5x5 box blur via an integral image: BRIEF compares smoothed pixels so noise does not flip bits. */
    private fun boxBlur(img: ByteArray, w: Int, h: Int): IntArray {
        val integral = IntArray((w + 1) * (h + 1))
        for (y in 0 until h) {
            var row = 0
            for (x in 0 until w) {
                row += img[y * w + x].toInt() and 0xFF
                integral[(y + 1) * (w + 1) + x + 1] = integral[y * (w + 1) + x + 1] + row
            }
        }
        val out = IntArray(w * h)
        for (y in 0 until h) for (x in 0 until w) {
            val x0 = (x - 2).coerceAtLeast(0)
            val y0 = (y - 2).coerceAtLeast(0)
            val x1 = min(w, x + 3)
            val y1 = min(h, y + 3)
            val s = integral[y1 * (w + 1) + x1] - integral[y0 * (w + 1) + x1] - integral[y1 * (w + 1) + x0] + integral[y0 * (w + 1) + x0]
            out[y * w + x] = s / ((x1 - x0) * (y1 - y0))
        }
        return out
    }
}
