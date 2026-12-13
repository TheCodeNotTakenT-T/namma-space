package com.rpk.nammacapture.ui

import android.graphics.Matrix
import android.graphics.RectF
import android.graphics.SurfaceTexture
import android.view.Surface
import android.view.TextureView
import androidx.compose.animation.AnimatedContent
import androidx.compose.animation.animateColorAsState
import androidx.compose.animation.core.RepeatMode
import androidx.compose.animation.core.animateFloat
import androidx.compose.animation.core.animateFloatAsState
import androidx.compose.animation.core.infiniteRepeatable
import androidx.compose.animation.core.rememberInfiniteTransition
import androidx.compose.animation.core.tween
import androidx.compose.animation.fadeIn
import androidx.compose.animation.fadeOut
import androidx.compose.animation.togetherWith
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.rounded.Block
import androidx.compose.material.icons.rounded.Lock
import androidx.compose.material.icons.rounded.LockOpen
import androidx.compose.material.icons.rounded.MeetingRoom
import androidx.compose.material3.Icon
import androidx.compose.material3.LinearProgressIndicator
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.alpha
import androidx.compose.ui.draw.clip
import androidx.compose.ui.geometry.CornerRadius
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.StrokeCap
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.foundation.verticalScroll
import androidx.compose.foundation.rememberScrollState
import com.rpk.nammacapture.quality.WalkGuide
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.compose.ui.viewinterop.AndroidView
import com.rpk.nammacapture.camera.Control
import com.rpk.nammacapture.camera.LockState
import com.rpk.nammacapture.quality.CheckItem
import com.rpk.nammacapture.quality.Coach
import com.rpk.nammacapture.quality.TimelineRow
import com.rpk.nammacapture.settings.Rules
import com.rpk.nammacapture.ui.theme.Palette
import kotlin.math.cos
import kotlin.math.max
import kotlin.math.sin

/** Dark glass used for every overlay, so the preview stays the main thing on screen. */
val Glass = Color(0x99000000)

// ---------------------------------------------------------------------------- preview

@Composable
fun CameraPreview(
    modifier: Modifier,
    onAvailable: (TextureView, SurfaceTexture) -> Unit,
    onDestroyed: () -> Unit,
) {
    AndroidView(modifier = modifier, factory = { ctx ->
        TextureView(ctx).apply {
            surfaceTextureListener = object : TextureView.SurfaceTextureListener {
                override fun onSurfaceTextureAvailable(st: SurfaceTexture, width: Int, height: Int) {
                    fitPreview(this@apply, width, height)
                    onAvailable(this@apply, st)
                }

                override fun onSurfaceTextureSizeChanged(st: SurfaceTexture, width: Int, height: Int) =
                    fitPreview(this@apply, width, height)

                override fun onSurfaceTextureDestroyed(st: SurfaceTexture): Boolean {
                    onDestroyed()
                    return true
                }

                override fun onSurfaceTextureUpdated(st: SurfaceTexture) = Unit
            }
        }
    })
}

/** The camera's 1920x1080 buffer shown upright in a landscape TextureView (Camera2 sample transform). */
private fun fitPreview(view: TextureView, width: Int, height: Int) {
    val rotation = view.display?.rotation ?: Surface.ROTATION_90
    val matrix = Matrix()
    if (rotation == Surface.ROTATION_90 || rotation == Surface.ROTATION_270) {
        val viewRect = RectF(0f, 0f, width.toFloat(), height.toFloat())
        val bufferRect = RectF(0f, 0f, 1080f, 1920f)
        val cx = viewRect.centerX()
        val cy = viewRect.centerY()
        bufferRect.offset(cx - bufferRect.centerX(), cy - bufferRect.centerY())
        matrix.setRectToRect(viewRect, bufferRect, Matrix.ScaleToFit.FILL)
        val scale = max(height / 1080f, width / 1920f)
        matrix.postScale(scale, scale, cx, cy)
        matrix.postRotate(90f * (rotation - 2), cx, cy)
    } else if (rotation == Surface.ROTATION_180) {
        matrix.postRotate(180f, width / 2f, height / 2f)
    }
    view.setTransform(matrix)
}

// ---------------------------------------------------------------------------- pills and chips

@Composable
fun Pill(modifier: Modifier = Modifier, onClick: (() -> Unit)? = null, content: @Composable () -> Unit) {
    Box(
        modifier
            .clip(RoundedCornerShape(50))
            .background(Glass)
            .then(if (onClick != null) Modifier.clickable(onClick = onClick) else Modifier)
            .padding(horizontal = 12.dp, vertical = 7.dp),
        contentAlignment = Alignment.Center,
    ) { content() }
}

/** "AE 🔒": grey and open before locking, white with a green lock once locked, amber when partial, red when refused. */
@Composable
fun LockChip(control: Control, metering: Boolean) {
    val (icon, tint, text) = when (control.state) {
        LockState.LOCKED -> Triple(Icons.Rounded.Lock, Palette.Good, Color.White)
        LockState.LIMITED -> Triple(if (metering) Icons.Rounded.LockOpen else Icons.Rounded.Lock, Palette.Warn, Palette.Warn)
        LockState.REFUSED -> Triple(Icons.Rounded.Block, Palette.Bad, Palette.Bad)
        LockState.READY -> Triple(Icons.Rounded.LockOpen, Color.White.copy(alpha = 0.55f), Color.White.copy(alpha = 0.7f))
    }
    Row(verticalAlignment = Alignment.CenterVertically) {
        Text(control.key, color = text, fontSize = 13.sp, fontWeight = FontWeight.SemiBold)
        Spacer(Modifier.width(3.dp))
        Icon(icon, null, tint = tint, modifier = Modifier.size(14.dp))
    }
}

/** While recording, the four lock chips fold into one: a lock (green when everything held) and the exposure. */
@Composable
fun LockSummary(controls: List<Control>, exposure: String) {
    val tint = when {
        controls.any { it.state == LockState.REFUSED } -> Palette.Bad
        controls.any { it.state == LockState.LIMITED } -> Palette.Warn
        else -> Palette.Good
    }
    Row(verticalAlignment = Alignment.CenterVertically) {
        Icon(Icons.Rounded.Lock, null, tint = tint, modifier = Modifier.size(14.dp))
        Spacer(Modifier.width(6.dp))
        Text(if (exposure.isEmpty()) "Locked" else exposure, color = Color.White, fontSize = 13.sp, fontWeight = FontWeight.Medium, maxLines = 1)
    }
}

/** A small coloured badge for a lasting condition (low light) that should not take over the coaching line. */
@Composable
fun Badge(text: String, color: Color) {
    Row(
        Modifier.clip(RoundedCornerShape(50)).background(Glass).padding(horizontal = 10.dp, vertical = 6.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Box(Modifier.size(7.dp).clip(CircleShape).background(color))
        Spacer(Modifier.width(6.dp))
        Text(text, color = color, fontSize = 12.sp, fontWeight = FontWeight.Medium, maxLines = 1)
    }
}

/** Which pass the walker is on and how much of it is left, from the coverage rings. */
fun coverageLabel(coverage: FloatArray): String {
    fun left(b: Int) = Rules.SECTORS - (0 until Rules.SECTORS).count { coverage[b * Rules.SECTORS + it] >= 1f }
    val eye = left(Rules.BAND_EYE) - (Rules.SECTORS - Rules.EYE_SECTORS_NEEDED)
    val floor = left(Rules.BAND_FLOOR) - (Rules.SECTORS - Rules.SLANT_SECTORS_NEEDED)
    val ceiling = left(Rules.BAND_CEILING) - (Rules.SECTORS - Rules.SLANT_SECTORS_NEEDED)
    return when {
        eye > 0 -> "${WalkGuide.EYE}\n$eye more"
        floor > 0 -> "${WalkGuide.FLOOR}\n$floor more"
        ceiling > 0 -> "${WalkGuide.HIGH}\n$ceiling more"
        else -> "Three angles covered"
    }
}

@Composable
fun RecTimer(text: String) {
    val blink = rememberInfiniteTransition(label = "rec")
    val a by blink.animateFloat(1f, 0.2f, infiniteRepeatable(tween(700), RepeatMode.Reverse), label = "recDot")
    Row(verticalAlignment = Alignment.CenterVertically) {
        Box(Modifier.size(9.dp).alpha(a).clip(CircleShape).background(Palette.Record))
        Spacer(Modifier.width(8.dp))
        Text(text, color = Color.White, fontSize = 15.sp, fontWeight = FontWeight.SemiBold)
    }
}

// ---------------------------------------------------------------------------- coaching

/** The single message at the bottom of the frame: a coloured dot, what is happening, what to do. */
@Composable
fun CoachPill(coach: Coach, modifier: Modifier = Modifier, progress: Float? = null) {
    val color by animateColorAsState(Palette.level(coach.level), label = "coach")
    Column(
        modifier
            .clip(RoundedCornerShape(22.dp))
            .background(Glass)
            .verticalScroll(rememberScrollState())
            .padding(horizontal = 16.dp, vertical = 9.dp),
        horizontalAlignment = Alignment.CenterHorizontally,
    ) {
        AnimatedContent(coach, transitionSpec = { fadeIn() togetherWith fadeOut() }, label = "coachText") { c ->
            Column(horizontalAlignment = Alignment.CenterHorizontally) {
                Row(verticalAlignment = Alignment.CenterVertically) {
                    Box(Modifier.size(8.dp).clip(CircleShape).background(color))
                    Spacer(Modifier.width(10.dp))
                    Text(c.title, color = Color.White, fontSize = 15.sp, fontWeight = FontWeight.SemiBold, textAlign = TextAlign.Center, lineHeight = 18.sp)
                }
                if (c.fix.isNotEmpty()) Text(c.fix, color = Color.White.copy(alpha = 0.9f), fontSize = 14.sp,
                    lineHeight = 17.sp, textAlign = TextAlign.Center)
            }
        }
        if (progress != null) {
            Spacer(Modifier.height(7.dp))
            LinearProgressIndicator(
                progress = { progress }, modifier = Modifier.width(220.dp).height(3.dp).clip(RoundedCornerShape(2.dp)),
                color = color, trackColor = Color.White.copy(alpha = 0.15f), drawStopIndicator = {},
            )
        }
    }
}

// ---------------------------------------------------------------------------- right rail

@Composable
fun QualityRing(score: Int, visible: Boolean, size: Dp = 66.dp) {
    val sweep by animateFloatAsState(if (visible) score / 100f else 0f, label = "ring")
    val color by animateColorAsState(if (visible) Palette.score(score) else Color.Transparent, label = "ringColor")
    Box(Modifier.size(size).alpha(if (visible) 1f else 0f), contentAlignment = Alignment.Center) {
        Canvas(Modifier.size(size)) {
            val stroke = 5.dp.toPx()
            val inset = stroke / 2
            val arc = Size(this.size.width - stroke, this.size.height - stroke)
            drawCircle(Glass, this.size.minDimension / 2)
            drawArc(Color.White.copy(alpha = 0.15f), -90f, 360f, false, Offset(inset, inset), arc, style = Stroke(stroke))
            drawArc(color, -90f, 360f * sweep, false, Offset(inset, inset), arc, style = Stroke(stroke, cap = StrokeCap.Round))
        }
        Column(horizontalAlignment = Alignment.CenterHorizontally) {
            Text("$score", color = Color.White, fontSize = 20.sp, fontWeight = FontWeight.Bold, lineHeight = 20.sp)
            Text("quality", color = Color.White.copy(alpha = 0.6f), fontSize = 9.sp, lineHeight = 10.sp)
        }
    }
}

@Composable
fun RecordButton(recording: Boolean, busy: Boolean, enabled: Boolean, onClick: () -> Unit) {
    val inner by animateFloatAsState(if (recording) 0.4f else 0.8f, label = "record")
    val corner by animateFloatAsState(if (recording) 0.2f else 0.5f, label = "corner")
    val spin = rememberInfiniteTransition(label = "busy")
    val angle by spin.animateFloat(0f, 360f, infiniteRepeatable(tween(1000)), label = "busyAngle")
    Box(
        Modifier.size(74.dp).clip(CircleShape).clickable(enabled = enabled && !busy, onClick = onClick),
        contentAlignment = Alignment.Center,
    ) {
        Canvas(Modifier.size(74.dp)) {
            val ring = 4.dp.toPx()
            if (busy) {
                drawCircle(Color.White.copy(alpha = 0.25f), this.size.minDimension / 2 - ring / 2, style = Stroke(ring))
                drawArc(Color.White, angle, 90f, false, Offset(ring / 2, ring / 2),
                    Size(this.size.width - ring, this.size.height - ring), style = Stroke(ring, cap = StrokeCap.Round))
            } else {
                drawCircle(if (enabled) Color.White else Color.White.copy(alpha = 0.35f), this.size.minDimension / 2 - ring / 2, style = Stroke(ring))
            }
            val s = this.size.width * inner
            drawRoundRect(
                color = if (enabled) Palette.Record else Palette.Record.copy(alpha = 0.35f),
                topLeft = Offset((this.size.width - s) / 2, (this.size.height - s) / 2),
                size = Size(s, s), cornerRadius = CornerRadius(s * corner, s * corner),
            )
        }
    }
}

// ---------------------------------------------------------------------------- left rail

@Composable
fun DoorwayButton(hold: Float?, onClick: () -> Unit) {
    val active = hold != null
    Column(horizontalAlignment = Alignment.CenterHorizontally) {
        Box(
            Modifier.size(56.dp).clip(CircleShape).background(if (active) Palette.Accent.copy(alpha = 0.3f) else Glass)
                .border(1.5.dp, if (active) Palette.Accent else Color.White.copy(alpha = 0.25f), CircleShape)
                .clickable(enabled = !active, onClick = onClick),
            contentAlignment = Alignment.Center,
        ) {
            if (hold != null) Canvas(Modifier.size(56.dp)) {
                val w = 3.dp.toPx()
                drawArc(Palette.Accent, -90f, 360f * hold, false, Offset(w / 2, w / 2),
                    Size(this.size.width - w, this.size.height - w), style = Stroke(w, cap = StrokeCap.Round))
            }
            Icon(Icons.Rounded.MeetingRoom, "Doorway", tint = Color.White, modifier = Modifier.size(24.dp))
        }
        Spacer(Modifier.height(4.dp))
        Text(if (active) "Hold" else "Doorway", color = Color.White.copy(alpha = 0.8f), fontSize = 11.sp)
    }
}

// ---------------------------------------------------------------------------- coverage

/**
 * Where the camera has looked: 12 directions (the start at the top) in three rings, inner the floor at a slant, middle
 * eye level, outer the wall-ceiling line. A cell turns green once enough good footage was filmed there.
 */
@Composable
fun CoverageDial(coverage: FloatArray, sector: Int, band: Int, modifier: Modifier = Modifier, size: Dp = 86.dp) {
    Canvas(modifier.size(size)) {
        val c = Offset(this.size.width / 2, this.size.height / 2)
        val outer = this.size.minDimension / 2
        drawCircle(Glass, outer, c)
        val ring = outer * 0.26f
        val step = 360f / Rules.SECTORS
        fun radius(b: Int) = outer * 0.94f - ring * (2 - b) - ring / 2
        for (b in 0..2) {
            val r = radius(b)
            for (k in 0 until Rules.SECTORS) {
                val v = coverage[b * Rules.SECTORS + k]
                val color = when {
                    v >= 1f -> Palette.Good
                    v > 0f -> Palette.Accent.copy(alpha = 0.3f + 0.5f * v)
                    else -> Color.White.copy(alpha = 0.12f)
                }
                drawArc(color, -90f + k * step + 2f, step - 4f, false, Offset(c.x - r, c.y - r), Size(2 * r, 2 * r),
                    style = Stroke(ring - 4f))
            }
        }
        val r = radius(band)
        val angle = Math.toRadians(-90.0 + (sector + 0.5) * step)
        drawCircle(Color.White, ring * 0.3f, Offset(c.x + r * cos(angle).toFloat(), c.y + r * sin(angle).toFloat()))
    }
}

@Composable
fun ChecklistRows(items: List<CheckItem>, modifier: Modifier = Modifier) {
    Column(modifier, verticalArrangement = Arrangement.spacedBy(8.dp)) {
        items.forEach { item ->
            Row(verticalAlignment = Alignment.CenterVertically) {
                Box(
                    Modifier.size(18.dp).clip(CircleShape)
                        .background(if (item.done) Palette.Good else Color.Transparent)
                        .border(1.5.dp, if (item.done) Palette.Good else Palette.Muted, CircleShape),
                    contentAlignment = Alignment.Center,
                ) {
                    if (item.done) Text("✓", color = Palette.Ink, fontSize = 11.sp, fontWeight = FontWeight.Bold)
                }
                Spacer(Modifier.width(10.dp))
                Text(item.title, color = if (item.done) Palette.Text else Palette.Muted, fontSize = 14.sp, modifier = Modifier.weight(1f))
                Text(item.detail, color = Palette.Muted, fontSize = 13.sp)
            }
        }
    }
}

// ---------------------------------------------------------------------------- turning speed

/**
 * Gyroscope turning speed against the limits in Settings: green up to the shutter-dependent target, amber up to
 * the smear limit, red above it.
 */
@Composable
fun TurnMeter(turnDegS: Float, target: Float, fast: Float, modifier: Modifier = Modifier) {
    val max = fast * 1.4f
    val color by animateColorAsState(
        when {
            turnDegS > fast -> Palette.Bad
            turnDegS > target -> Palette.Warn
            else -> Palette.Good
        }, label = "turn",
    )
    Column(modifier, horizontalAlignment = Alignment.CenterHorizontally) {
        Canvas(Modifier.width(64.dp).height(6.dp)) {
            val w = this.size.width
            val h = this.size.height
            fun x(v: Float) = (v / max).coerceIn(0f, 1f) * w
            drawRoundRect(Palette.Good.copy(alpha = 0.25f), Offset(0f, 0f), Size(x(target), h), CornerRadius(h / 2))
            drawRect(Palette.Warn.copy(alpha = 0.25f), Offset(x(target), 0f), Size(x(fast) - x(target), h))
            drawRoundRect(Palette.Bad.copy(alpha = 0.25f), Offset(x(fast), 0f), Size(w - x(fast), h), CornerRadius(h / 2))
            val p = x(turnDegS)
            drawCircle(color, h * 0.9f, Offset(p.coerceIn(h, w - h), h / 2))
        }
        Spacer(Modifier.height(3.dp))
        Text("${turnDegS.toInt()}°/s  turning", color = color, fontSize = 11.sp, fontWeight = FontWeight.Medium)
    }
}

// ---------------------------------------------------------------------------- debug numbers

/** The raw live numbers of the latest analysed frame (the same values that go into the timeline CSV). */
@Composable
fun DebugOverlay(r: TimelineRow, modifier: Modifier = Modifier) {
    fun f(v: Double, d: Int) = if (v.isNaN()) "–" else String.format(java.util.Locale.US, "%.${d}f", v)
    val shutter = if (r.exposureNs > 0) "1/${Math.round(1e9 / r.exposureNs)}" else "–"
    val focus = if (r.focusDiopters > 0f) f(1.0 / r.focusDiopters, 2) + " m" else "–"
    val height = when (r.heightSource) {
        "barometer" -> f(r.heightM.toDouble(), 2) + " m baro"
        "estimated" -> "~" + f(r.heightM.toDouble(), 2) + " m est"
        else -> "–"
    }
    val lines = listOf(
        "t ${f(r.t, 2)}s  live ${r.livePct}%  ${f(r.analysisHz, 1)} Hz",
        "sharp ${f(r.sharpness, 0)} (${f(r.sharpRel, 2)}×)  corners ${r.corners}",
        "track ${f(r.trackedShare, 2)}  flow ${f(r.flowPx, 1)}px  blur~${f(r.blurPxPredicted, 1)}px",
        "turn ${f(r.turnDegS, 0)}°/s  shake ${f(r.shakeDegS.toDouble(), 0)}",
        "roll ${f(r.rollDeg.toDouble(), 0)}  pitch ${f(r.pitchDeg.toDouble(), 0)}  head ${f(r.headingDeg.toDouble(), 0)}",
        "height $height  bounce ${f(r.bounceMs2.toDouble(), 1)}",
        "bright ${f(r.luma, 0)}  white ${f(100 * r.whiteShare, 1)}%  moving ${r.movingBlocks}/${r.blockCount}",
        "$shutter  ISO ${r.iso}  focus $focus",
        "dropped ${r.droppedFrames}  steps " + if (r.steps > 0) r.steps.toString() else "unavailable",
        "warn " + (r.warnings.joinToString(" ") { it.name.lowercase() }.ifEmpty { "–" }),
    )
    Column(modifier.clip(RoundedCornerShape(10.dp)).background(Color(0xB3000000)).padding(horizontal = 8.dp, vertical = 6.dp)) {
        lines.forEach {
            Text(it, color = Color(0xFFB9F6CA), fontSize = 10.sp, lineHeight = 12.sp,
                fontFamily = androidx.compose.ui.text.font.FontFamily.Monospace, maxLines = 1)
        }
    }
}
