package com.rpk.nammacapture.analysis

import com.rpk.nammacapture.settings.Rules

import kotlin.math.abs
import kotlin.math.floor
import kotlin.math.max
import kotlin.math.min
import kotlin.math.roundToInt
import kotlin.math.sqrt

/** A greyscale (luma) frame; [data] is width*height bytes, row-major. */
class LumaFrame(val width: Int, val height: Int, val data: ByteArray, val timestampNs: Long)

/** What one analysed frame shows, measured the way the pipeline's frames stage and capture-check measure it. */
class FrameMetrics(
    val timestampNs: Long,
    /** Seconds since the previous analysed frame (0 for the first). */
    val dtSec: Double,
    /** Variance of the Laplacian on the small (<= 480 px) frame: compare it with the surrounding seconds, never across scenes. */
    val sharpness: Double,
    /** Median tracked image motion since the previous frame, as a fraction of the width; NaN when tracking failed. */
    val flowFrac: Double,
    /** Median tracked motion in pixels of the 320-wide frame (0 when tracking failed). */
    val flowPx: Double,
    /** Blocks of the frame that changed more than the rest since the last frame (people, fans), and how many there are. */
    val movingBlocks: Int,
    val blockCount: Int,
    /** Trackable corners in a 320-pixel-wide frame (Shi-Tomasi): a furnished view has ~100, a plain wall ~20. */
    val corners: Int,
    /** Share of the previous frame's corners still found in this one (forward-backward checked): overlap. */
    val trackedShare: Double,
    /** Mean brightness 0..255 and the share of pure-white pixels. */
    val luma: Double,
    val clippedShare: Double,
    /** The 320-wide frame and its strongest corners (x, y pairs), for loop-closure matching and the start ghost. */
    val small: ByteArray,
    val smallWidth: Int,
    val smallHeight: Int,
    val keypoints: FloatArray,
    /** The brightness (0..255) at which the brightest Rules.HIGHLIGHT_SHARE of the frame starts. */
    val highlight: Int = 0,
    /** First brightness below the brightest 2.5%. A small lamp can fill the
     * brighter 1.5% even if the rest of the image has exposure headroom. */
    val windowHighlight: Int = highlight,
    val shadowShare: Double = 0.0,
    val shiftX: Double = 0.0,
    val spreadX: Double = 0.0,
    val spreadY: Double = 0.0,
)

/**
 * Live frame analysis in plain Kotlin (no native libraries), on the 320-480 px grayscale analysis stream. Variance of
 * the Laplacian for sharpness; Shi-Tomasi corners and pyramidal Lucas-Kanade flow (1 px forward-backward check) on a
 * 320-wide copy, as namma-space's capture check measures them; and a block difference against the previous frame,
 * shifted by the measured flow, that shows what moved by itself in the scene.
 */
class FrameAnalyzer {
    companion object {
        const val SMALL_WIDTH = Rules.FLOW_WIDTH
        private const val MAX_CORNERS = 500
        private const val QUALITY = Rules.CORNER_QUALITY
        private const val MIN_DISTANCE = Rules.CORNER_MIN_DISTANCE
        private const val MIN_RESPONSE = Rules.CORNER_MIN_RESPONSE
        private const val MAX_TRACKED = 150
        private const val LEVELS = 3
        private const val WIN = 7          // 15x15 window per pyramid level
        private const val MAX_ITER = 10
    }

    private class Img(val w: Int, val h: Int, val px: FloatArray) {
        val gx: FloatArray by lazy { grad(true) }
        val gy: FloatArray by lazy { grad(false) }

        private fun grad(horizontal: Boolean): FloatArray {
            val out = FloatArray(w * h)
            for (y in 1 until h - 1) {
                val row = y * w
                for (x in 1 until w - 1) {
                    val i = row + x
                    out[i] = if (horizontal) (px[i + 1] - px[i - 1]) * 0.5f else (px[i + w] - px[i - w]) * 0.5f
                }
            }
            return out
        }

        fun half(): Img {
            val nw = w / 2
            val nh = h / 2
            val out = FloatArray(nw * nh)
            for (y in 0 until nh) for (x in 0 until nw) {
                val i = 2 * y * w + 2 * x
                out[y * nw + x] = (px[i] + px[i + 1] + px[i + w] + px[i + w + 1]) * 0.25f
            }
            return Img(nw, nh, out)
        }
    }

    private class Pyramid(base: Img) {
        val levels: Array<Img>

        init {
            val list = ArrayList<Img>(LEVELS)
            list += base
            while (list.size < LEVELS) list += list.last().half()
            levels = list.toTypedArray()
        }
    }

    private var prev: Pyramid? = null
    private var prevSmall: ByteArray? = null
    private var prevPoints: FloatArray? = null
    private var prevTimestamp = Long.MIN_VALUE
    private val tI = FloatArray((2 * WIN + 1) * (2 * WIN + 1))
    private val tX = FloatArray(tI.size)
    private val tY = FloatArray(tI.size)
    private val flowOut = FloatArray(2)
    private val backOut = FloatArray(2)

    fun reset() {
        prev = null
        prevSmall = null
        prevPoints = null
        prevTimestamp = Long.MIN_VALUE
    }

    fun analyze(input: LumaFrame): FrameMetrics {
        val frame = if (input.width <= Rules.ANALYSIS_MAX_WIDTH) input else {
            val w = Rules.ANALYSIS_MAX_WIDTH
            val h = max(16, (input.height.toFloat() * w / input.width).roundToInt())
            LumaFrame(w, h, resizeArea(input.data, input.width, input.height, w, h), input.timestampNs)
        }
        val sharp = laplacianVariance(frame.data, frame.width, frame.height)
        val sh = max(16, ((frame.height.toFloat() * SMALL_WIDTH / frame.width) / 2f).roundToInt() * 2)
        val small = resizeArea(frame.data, frame.width, frame.height, SMALL_WIDTH, sh)
        var sum = 0L
        var clipped = 0
        val pixels = FloatArray(small.size)
        val histogram = IntArray(256)
        for (i in small.indices) {
            val v = small[i].toInt() and 0xFF
            pixels[i] = v.toFloat()
            sum += v
            histogram[v]++
            if (v >= 250) clipped++
        }
        var highlight = 255
        var above = histogram[255]
        while (highlight > 0 && above < Rules.HIGHLIGHT_SHARE * small.size) above += histogram[--highlight]
        var windowHighlight = highlight
        while (windowHighlight > 0 && above <= Rules.WHITE_BUDGET * small.size) above += histogram[--windowHighlight]
        val pyramid = Pyramid(Img(SMALL_WIDTH, sh, pixels))
        val points = corners(pyramid.levels[0])

        var flow = Double.NaN
        var flowPx = 0.0
        var spreadX = 0.0
        var spreadY = 0.0
        var shiftX = 0f
        var shiftY = 0f
        var share = 0.0
        val p = prev
        val pp = prevPoints
        if (p != null && pp != null && p.levels[0].h == sh) {
            val n = min(pp.size / 2, MAX_TRACKED)
            if (n >= 20) {
                val motions = ArrayList<Float>(n)
                val xs = ArrayList<Float>(n)
                val ys = ArrayList<Float>(n)
                for (k in 0 until n) {
                    val x = pp[2 * k]
                    val y = pp[2 * k + 1]
                    if (!lk(p, pyramid, x, y, flowOut)) continue
                    val nx = x + flowOut[0]
                    val ny = y + flowOut[1]
                    if (!lk(pyramid, p, nx, ny, backOut)) continue
                    val ex = nx + backOut[0] - x
                    val ey = ny + backOut[1] - y
                    if (ex * ex + ey * ey >= 1f) continue
                    motions += sqrt(flowOut[0] * flowOut[0] + flowOut[1] * flowOut[1])
                    xs += flowOut[0]
                    ys += flowOut[1]
                }
                share = motions.size.toDouble() / n
                if (motions.size >= 20) {
                    motions.sort()
                    xs.sort()
                    ys.sort()
                    flowPx = motions[motions.size / 2].toDouble()
                    flow = flowPx / SMALL_WIDTH
                    shiftX = xs[xs.size / 2]
                    shiftY = ys[ys.size / 2]
                    spreadX = (xs[4 * xs.size / 5] - xs[xs.size / 5]).toDouble()
                    spreadY = (ys[4 * ys.size / 5] - ys[ys.size / 5]).toDouble()
                }
            }
        }
        val (moving, blocks) = prevSmall?.takeIf { it.size == small.size }?.let { movingBlocks(it, small, sh, shiftX, shiftY) } ?: (0 to 0)
        val dt = if (prevTimestamp == Long.MIN_VALUE) 0.0 else (frame.timestampNs - prevTimestamp) / 1e9
        prev = pyramid
        prevSmall = small
        prevPoints = points
        prevTimestamp = frame.timestampNs
        return FrameMetrics(
            timestampNs = frame.timestampNs, dtSec = dt, sharpness = sharp, flowFrac = flow, flowPx = flowPx,
            movingBlocks = moving, blockCount = blocks, corners = points.size / 2,
            trackedShare = share, luma = sum.toDouble() / small.size, clippedShare = clipped.toDouble() / small.size,
            small = small, smallWidth = SMALL_WIDTH, smallHeight = sh, keypoints = points,
            highlight = highlight,
            windowHighlight = windowHighlight, shadowShare = (0..45).sumOf { histogram[it] }.toDouble() / small.size,
            shiftX = shiftX.toDouble(), spreadX = spreadX, spreadY = spreadY,
        )
    }

    // ------------------------------------------------------------------ sharpness

    /** Variance of the Laplacian (OpenCV's 3x3 kernel): high for crisp edges, low for blur. */
    private fun laplacianVariance(d: ByteArray, w: Int, h: Int): Double {
        var sum = 0.0
        var sq = 0.0
        var n = 0
        for (y in 1 until h - 1) {
            val r = y * w
            for (x in 1 until w - 1) {
                val i = r + x
                val lap = 2 * ((d[i - w - 1].toInt() and 0xFF) + (d[i - w + 1].toInt() and 0xFF) +
                    (d[i + w - 1].toInt() and 0xFF) + (d[i + w + 1].toInt() and 0xFF)) - 8 * (d[i].toInt() and 0xFF)
                sum += lap
                sq += lap.toDouble() * lap
                n++
            }
        }
        if (n == 0) return 0.0
        val mean = sum / n
        return max(sq / n - mean * mean, 1e-6)
    }

    // ------------------------------------------------------------------ moving things

    /**
     * Blocks that changed more than the frame as a whole since the previous frame, after shifting the previous frame by
     * the measured image motion (sub-pixel, bilinear). With the phone nearly still that is something moving by itself:
     * a person, a fan. A block only counts when its change is also well beyond what its own texture explains: on a
     * patterned surface a fraction of a pixel of leftover camera motion changes every pixel a lot. (11 Dec, R01: the
     * whole-pixel shift and no texture check flagged 33% of a still, bright take as "moving"; with both, 2%.)
     * Returns (moving blocks, blocks checked).
     */
    private fun movingBlocks(prevImg: ByteArray, cur: ByteArray, h: Int, sx: Float, sy: Float): Pair<Int, Int> {
        val w = SMALL_WIDTH
        val bs = Rules.MOVING_BLOCK_PX
        val ix = floor(sx).toInt()
        val iy = floor(sy).toInt()
        val fx = sx - ix
        val fy = sy - iy
        val bw = w / bs
        val bh = h / bs
        val diffs = ArrayList<Double>(bw * bh)
        val textures = ArrayList<Double>(bw * bh)
        fun p(img: ByteArray, x: Int, y: Int) = (img[y * w + x].toInt() and 0xFF).toFloat()
        for (by in 1 until bh - 1) for (bx in 1 until bw - 1) {
            var sum = 0f
            var tex = 0f
            var n = 0
            for (y in by * bs until (by + 1) * bs) {
                val py = y - iy - 1
                if (py < 0 || py + 1 >= h || y < 1 || y + 1 >= h) continue
                for (x in bx * bs until (bx + 1) * bs) {
                    val px = x - ix - 1
                    if (px < 0 || px + 1 >= w || x < 1 || x + 1 >= w) continue
                    // The previous frame at (x - sx, y - sy), bilinear.
                    val a = p(prevImg, px, py) * fx + p(prevImg, px + 1, py) * (1 - fx)
                    val b = p(prevImg, px, py + 1) * fx + p(prevImg, px + 1, py + 1) * (1 - fx)
                    val prevVal = a * fy + b * (1 - fy)
                    sum += abs(p(cur, x, y) - prevVal)
                    tex += (abs(p(cur, x + 1, y) - p(cur, x - 1, y)) + abs(p(cur, x, y + 1) - p(cur, x, y - 1))) * 0.25f
                    n++
                }
            }
            if (n > bs * bs / 2) {
                diffs += (sum / n).toDouble()
                textures += (tex / n).toDouble()
            }
        }
        if (diffs.size < 10) return 0 to 0
        val typical = diffs.sorted()[diffs.size / 2]
        val moving = diffs.indices.count { i ->
            diffs[i] - typical > Rules.MOVING_BLOCK_DIFF &&
                diffs[i] > Rules.MOVING_TEXTURE_FACTOR * textures[i] + Rules.MOVING_TEXTURE_FLOOR
        }
        return moving to diffs.size
    }

    // ------------------------------------------------------------------ corners

    /** Shi-Tomasi corners (block 3, Sobel 3), strongest first, at least MIN_DISTANCE apart. Returns x, y pairs. */
    private fun corners(img: Img): FloatArray {
        val w = img.w
        val h = img.h
        val p = img.px
        val a = FloatArray(w * h)
        val b = FloatArray(w * h)
        val c = FloatArray(w * h)
        for (y in 1 until h - 1) for (x in 1 until w - 1) {
            val i = y * w + x
            val gx = (p[i - w + 1] + 2 * p[i + 1] + p[i + w + 1]) - (p[i - w - 1] + 2 * p[i - 1] + p[i + w - 1])
            val gy = (p[i + w - 1] + 2 * p[i + w] + p[i + w + 1]) - (p[i - w - 1] + 2 * p[i - w] + p[i - w + 1])
            a[i] = gx * gx
            b[i] = gx * gy
            c[i] = gy * gy
        }
        val eig = FloatArray(w * h)
        var maxE = 0f
        for (y in 2 until h - 2) for (x in 2 until w - 2) {
            var sa = 0f
            var sb = 0f
            var sc = 0f
            for (dy in -1..1) {
                val r = (y + dy) * w + x
                sa += a[r - 1] + a[r] + a[r + 1]
                sb += b[r - 1] + b[r] + b[r + 1]
                sc += c[r - 1] + c[r] + c[r + 1]
            }
            val e = ((sa + sc) - sqrt((sa - sc) * (sa - sc) + 4 * sb * sb)) * 0.5f / 9f
            eig[y * w + x] = e
            if (e > maxE) maxE = e
        }
        val threshold = max(QUALITY * maxE, MIN_RESPONSE)
        val candidates = ArrayList<Long>()  // (response bits << 32) | index, so sorting by value sorts by response
        val border = WIN + 2
        for (y in border until h - border) for (x in border until w - border) {
            val i = y * w + x
            val e = eig[i]
            if (e <= threshold) continue
            if (e < eig[i - 1] || e < eig[i + 1] || e < eig[i - w] || e < eig[i + w] ||
                e < eig[i - w - 1] || e < eig[i - w + 1] || e < eig[i + w - 1] || e < eig[i + w + 1]) continue
            candidates += (java.lang.Float.floatToIntBits(e).toLong() shl 32) or i.toLong()
        }
        candidates.sortDescending()
        val cell = MIN_DISTANCE
        val gw = (w + cell - 1) / cell
        val gh = (h + cell - 1) / cell
        val grid = arrayOfNulls<IntArray>(gw * gh)
        val out = FloatArray(2 * min(MAX_CORNERS, candidates.size))
        var count = 0
        val minSq = MIN_DISTANCE * MIN_DISTANCE
        for (packed in candidates) {
            if (count >= MAX_CORNERS) break
            val i = (packed and 0xFFFFFFFFL).toInt()
            val x = i % w
            val y = i / w
            val cx = x / cell
            val cy = y / cell
            var ok = true
            loop@ for (yy in max(0, cy - 1)..min(gh - 1, cy + 1)) for (xx in max(0, cx - 1)..min(gw - 1, cx + 1)) {
                val members = grid[yy * gw + xx] ?: continue
                for (m in members) {
                    val dx = m % w - x
                    val dy = m / w - y
                    if (dx * dx + dy * dy < minSq) {
                        ok = false
                        break@loop
                    }
                }
            }
            if (!ok) continue
            val slot = cy * gw + cx
            grid[slot] = (grid[slot] ?: IntArray(0)) + i
            out[2 * count] = x.toFloat()
            out[2 * count + 1] = y.toFloat()
            count++
        }
        return out.copyOf(2 * count)
    }

    // ------------------------------------------------------------------ Lucas-Kanade

    /** Pyramidal Lucas-Kanade (Bouguet) from (x, y) in [a] to [b]; writes the displacement to [out]. */
    private fun lk(a: Pyramid, b: Pyramid, x: Float, y: Float, out: FloatArray): Boolean {
        var gx = 0f
        var gy = 0f
        for (level in LEVELS - 1 downTo 0) {
            val A = a.levels[level]
            val B = b.levels[level]
            val s = 1f / (1 shl level)
            val px = x * s
            val py = y * s
            if (!inside(A, px, py)) {
                if (level == 0) return false
                gx *= 2f
                gy *= 2f
                continue
            }
            // Template and its gradients around the point in A.
            val x0 = floor(px).toInt()
            val y0 = floor(py).toInt()
            val fx = px - x0
            val fy = py - y0
            var gxx = 0f
            var gxy = 0f
            var gyy = 0f
            var k = 0
            for (j in -WIN..WIN) {
                var idx = (y0 + j) * A.w + x0 - WIN
                for (i in -WIN..WIN) {
                    tI[k] = bilinear(A.px, idx, A.w, fx, fy)
                    val ix = bilinear(A.gx, idx, A.w, fx, fy)
                    val iy = bilinear(A.gy, idx, A.w, fx, fy)
                    tX[k] = ix
                    tY[k] = iy
                    gxx += ix * ix
                    gxy += ix * iy
                    gyy += iy * iy
                    k++
                    idx++
                }
            }
            val det = gxx * gyy - gxy * gxy
            val minEig = ((gxx + gyy) - sqrt((gxx - gyy) * (gxx - gyy) + 4 * gxy * gxy)) * 0.5f / tI.size
            if (det < 1e-3f || minEig < 0.05f) return false
            var dx = 0f
            var dy = 0f
            for (iter in 0 until MAX_ITER) {
                val qx = px + gx + dx
                val qy = py + gy + dy
                if (!inside(B, qx, qy)) return false
                val bx0 = floor(qx).toInt()
                val by0 = floor(qy).toInt()
                val bfx = qx - bx0
                val bfy = qy - by0
                var ex = 0f
                var ey = 0f
                k = 0
                for (j in -WIN..WIN) {
                    var idx = (by0 + j) * B.w + bx0 - WIN
                    for (i in -WIN..WIN) {
                        val diff = tI[k] - bilinear(B.px, idx, B.w, bfx, bfy)
                        ex += diff * tX[k]
                        ey += diff * tY[k]
                        k++
                        idx++
                    }
                }
                val ux = (gyy * ex - gxy * ey) / det
                val uy = (gxx * ey - gxy * ex) / det
                dx += ux
                dy += uy
                if (ux * ux + uy * uy < 0.0009f) break
            }
            if (level > 0) {
                gx = 2f * (gx + dx)
                gy = 2f * (gy + dy)
            } else {
                gx += dx
                gy += dy
            }
        }
        if (abs(gx) > SMALL_WIDTH || abs(gy) > SMALL_WIDTH) return false
        out[0] = gx
        out[1] = gy
        return true
    }

    private fun inside(img: Img, x: Float, y: Float) =
        x >= WIN + 1 && y >= WIN + 1 && x < img.w - WIN - 2 && y < img.h - WIN - 2

    private fun bilinear(p: FloatArray, idx: Int, w: Int, fx: Float, fy: Float): Float {
        val top = p[idx] + (p[idx + 1] - p[idx]) * fx
        val bottom = p[idx + w] + (p[idx + w + 1] - p[idx + w]) * fx
        return top + (bottom - top) * fy
    }
}

/** Area-average resize of a greyscale image (like OpenCV's INTER_AREA when shrinking). */
fun resizeArea(src: ByteArray, sw: Int, sh: Int, dw: Int, dh: Int): ByteArray {
    val out = ByteArray(dw * dh)
    for (y in 0 until dh) {
        val y0 = y * sh / dh
        val y1 = max(y0 + 1, (y + 1) * sh / dh)
        for (x in 0 until dw) {
            val x0 = x * sw / dw
            val x1 = max(x0 + 1, (x + 1) * sw / dw)
            var sum = 0
            for (yy in y0 until y1) {
                val r = yy * sw
                for (xx in x0 until x1) sum += src[r + xx].toInt() and 0xFF
            }
            out[y * dw + x] = (sum / ((y1 - y0) * (x1 - x0))).toByte()
        }
    }
    return out
}
