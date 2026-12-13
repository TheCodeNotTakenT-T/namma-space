package com.rpk.nammacapture.ui

import android.os.SystemClock
import androidx.compose.foundation.Image
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.WindowInsets
import androidx.compose.foundation.layout.aspectRatio
import androidx.compose.foundation.layout.fillMaxHeight
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.safeDrawing
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.layout.windowInsetsPadding
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.KeyboardActions
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.rounded.Edit
import androidx.compose.material.icons.rounded.Tune
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.Icon
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.OutlinedTextFieldDefaults
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableFloatStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.alpha
import androidx.compose.ui.draw.clip
import androidx.compose.ui.draw.rotate
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.hapticfeedback.HapticFeedbackType
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.platform.LocalHapticFeedback
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.ImeAction
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.mutableLongStateOf
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.unit.Density
import androidx.compose.ui.text.style.TextOverflow
import com.rpk.nammacapture.CaptureViewModel
import com.rpk.nammacapture.LightCheck
import com.rpk.nammacapture.UiState
import com.rpk.nammacapture.camera.Control
import com.rpk.nammacapture.camera.LockState
import com.rpk.nammacapture.quality.Coach
import com.rpk.nammacapture.quality.CoachLevel
import com.rpk.nammacapture.quality.Issue
import com.rpk.nammacapture.quality.QualityMonitor
import com.rpk.nammacapture.quality.WalkGuide
import com.rpk.nammacapture.settings.Rules
import com.rpk.nammacapture.settings.LightMode
import com.rpk.nammacapture.quality.clock
import com.rpk.nammacapture.ui.theme.Palette
import kotlinx.coroutines.delay

@Composable
fun CaptureScreen(state: UiState, vm: CaptureViewModel) {
    val live = state.live
    val haptics = LocalHapticFeedback.current
    var editingName by remember { mutableStateOf(false) }
    val metering = state.meteringSince > 0L
    var meterProgress by remember { mutableFloatStateOf(0f) }
    LaunchedEffect(state.meteringSince) {
        while (state.meteringSince > 0L) {
            meterProgress = ((SystemClock.elapsedRealtime() - state.meteringSince) / vm.spec.meterMs.toFloat()).coerceIn(0f, 1f)
            delay(50)
        }
        meterProgress = 0f
    }
    // One short buzz for a new serious problem (at most every 5 s), three for the red alarm: never a continuous drone.
    var lastBuzz by remember { mutableLongStateOf(0L) }
    LaunchedEffect(live.coach.title, live.coach.level) {
        val now = SystemClock.elapsedRealtime()
        if (state.recording && live.coach.level == CoachLevel.BAD && now - lastBuzz > 5_000) {
            lastBuzz = now
            haptics.performHapticFeedback(HapticFeedbackType.LongPress)
        }
    }
    // One buzz when the room is fully covered, so the walker knows without looking.
    val covered = state.recording && live.coach.title in setOf(QualityMonitor.CLOSE_PASS, WalkGuide.SIDE, WalkGuide.SEEN, "Room covered")
    var buzzed by remember(state.recording) { mutableStateOf(false) }
    LaunchedEffect(covered) {
        if (covered && !buzzed) {
            buzzed = true
            haptics.performHapticFeedback(HapticFeedbackType.LongPress)
        }
    }
    val lightDone = state.lightCheck == LightCheck.AIM
    LaunchedEffect(lightDone) { if (lightDone) haptics.performHapticFeedback(HapticFeedbackType.LongPress) }
    LaunchedEffect(live.alarm) {
        if (live.alarm != null) repeat(3) {
            haptics.performHapticFeedback(HapticFeedbackType.LongPress)
            delay(400)
        }
    }

    Box(Modifier.fillMaxSize().background(Color.Black)) {
        // ------------------------------------------------------------ the picture
        val frame = Modifier.align(Alignment.Center).fillMaxHeight().aspectRatio(16f / 9f, matchHeightConstraintsFirst = true)
        CameraPreview(frame, onAvailable = vm::attachPreview, onDestroyed = vm::detachPreview)
        val ghost = state.ghost
        if (state.returning && ghost != null) {
            Image(ghost, "Starting view", frame.alpha(0.38f).rotate((state.camera?.orientationHint ?: 0).toFloat()),
                contentScale = ContentScale.FillBounds)
        }

        // The HUD is dense: cap the phone's font scale so large system text cannot push the pieces into each other.
        val density = LocalDensity.current
        CompositionLocalProvider(LocalDensity provides Density(density.density, density.fontScale.coerceAtMost(1.1f))) {
            Hud(state, vm, metering, meterProgress) { editingName = true }
        }

        // ------------------------------------------------------------ dialogs
        if (state.askReturn) Dialog {
            Text("Close the loop first?", color = Palette.Text, fontSize = 18.sp, fontWeight = FontWeight.SemiBold)
            Spacer(Modifier.height(6.dp))
            Text(
                "Walk back to where you started and face the same way. The starting view shows faintly to line up with: " +
                    "returning lets the reconstruction correct its drift.",
                color = Palette.Muted, fontSize = 14.sp,
            )
            Spacer(Modifier.height(16.dp))
            Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                Button(onClick = vm::guideBack, colors = ButtonDefaults.buttonColors(containerColor = Palette.Accent)) { Text("Guide me back") }
                TextButton(onClick = vm::stopNow) { Text("Stop now", color = Palette.Text) }
                TextButton(onClick = vm::keepFilming) { Text("Keep filming", color = Palette.Muted) }
            }
        }

        if (editingName) {
            var text by remember { mutableStateOf(state.clipName) }
            Dialog {
                Text("Clip name", color = Palette.Text, fontSize = 18.sp, fontWeight = FontWeight.SemiBold)
                Spacer(Modifier.height(4.dp))
                Text("In walking order: R01_GF_Hall, R02_GF_Kitchen, R03_Stairs…", color = Palette.Muted, fontSize = 13.sp)
                Spacer(Modifier.height(12.dp))
                OutlinedTextField(
                    value = text, onValueChange = { text = it.take(60) }, singleLine = true,
                    keyboardOptions = KeyboardOptions(imeAction = ImeAction.Done),
                    keyboardActions = KeyboardActions(onDone = { vm.setClipName(text); editingName = false }),
                    colors = OutlinedTextFieldDefaults.colors(focusedBorderColor = Palette.Accent, cursorColor = Palette.Accent),
                    modifier = Modifier.fillMaxWidth(),
                )
                Spacer(Modifier.height(14.dp))
                Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    Button(onClick = { vm.setClipName(text); editingName = false },
                        colors = ButtonDefaults.buttonColors(containerColor = Palette.Accent)) { Text("Save") }
                    TextButton(onClick = { editingName = false }) { Text("Cancel", color = Palette.Muted) }
                }
            }
        }

        if (state.askCalibrate) Dialog {
            Text("Set eye level first", color = Palette.Text, fontSize = 18.sp, fontWeight = FontWeight.SemiBold)
            Spacer(Modifier.height(6.dp))
            Text(
                "Hold the phone at eye level, sideways and level, the way you will film the main pass. The app then " +
                    "warns when the phone drifts up and down, and the virtual visitor walks at this height.",
                color = Palette.Muted, fontSize = 14.sp,
            )
            if (!state.hasBarometer) {
                Spacer(Modifier.height(8.dp))
                Text(
                    "This phone has no barometer: height is estimated from the accelerometer, so the app catches the phone " +
                        "bobbing up and down while you walk, but not slow drops to a low height.",
                    color = Palette.Warn, fontSize = 13.sp,
                )
            }
            Spacer(Modifier.height(16.dp))
            Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                Button(onClick = vm::calibrateAndStart, colors = ButtonDefaults.buttonColors(containerColor = Palette.Accent)) {
                    Text("Calibrate and record")
                }
                TextButton(onClick = vm::dismissCalibrate) { Text("Cancel", color = Palette.Muted) }
            }
        }

        if (state.showSettings) SettingsSheet(
            sideViews = state.sideViews, onSideViews = vm::setSideViews,
            plan = state.plan, resolution = state.resolution, supports4k = state.supports4k,
            debug = state.debug, note = state.settingsNote, onPlan = vm::setPlan, onResolution = vm::setResolution,
            onDebug = vm::toggleDebug, onClose = vm::closeSettings,
        )

        state.error?.let { message ->
            Dialog {
                Text("Camera problem", color = Palette.Bad, fontSize = 18.sp, fontWeight = FontWeight.SemiBold)
                Spacer(Modifier.height(6.dp))
                Text(message, color = Palette.Text, fontSize = 14.sp)
                Spacer(Modifier.height(16.dp))
                Button(onClick = vm::retryCamera, colors = ButtonDefaults.buttonColors(containerColor = Palette.Accent)) { Text("Try again") }
            }
        }

        if (state.saving) {
            Box(Modifier.fillMaxSize().background(Color.Black.copy(alpha = 0.6f)), contentAlignment = Alignment.Center) {
                Column(horizontalAlignment = Alignment.CenterHorizontally) {
                    CircularProgressIndicator(color = Palette.Accent)
                    Spacer(Modifier.height(14.dp))
                    Text("Checking the take…", color = Palette.Text, fontSize = 15.sp)
                }
            }
        }
    }
}

@Composable
private fun Hud(state: UiState, vm: CaptureViewModel, metering: Boolean, meterProgress: Float, onRename: () -> Unit) {
    val live = state.live
    val dim = Color.White.copy(alpha = 0.6f)
    val checking = state.lightCheck != LightCheck.NONE
    Column(Modifier.fillMaxSize().windowInsetsPadding(WindowInsets.safeDrawing).padding(horizontal = 16.dp, vertical = 12.dp)) {
        // ------------------------------------------------------------ top bar: one row, nothing stacked under it
        Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
            Box(Modifier.weight(1f), contentAlignment = Alignment.CenterStart) {
                when {
                    state.recording -> Pill { RecTimer(clock(live.elapsedSec)) }
                    metering -> Pill { Text("Metering…", color = Color.White, fontSize = 14.sp, fontWeight = FontWeight.Medium) }
                    checking -> Pill(onClick = vm::cancelLightCheck) {
                        Text("Cancel", color = Color.White, fontSize = 14.sp, fontWeight = FontWeight.Medium)
                    }
                    else -> Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                        Pill(onClick = onRename) {
                            Row(verticalAlignment = Alignment.CenterVertically) {
                                Text(state.clipName, color = Color.White, fontSize = 14.sp, fontWeight = FontWeight.Medium, maxLines = 1)
                                Spacer(Modifier.width(6.dp))
                                Icon(Icons.Rounded.Edit, "Rename", tint = dim, modifier = Modifier.size(14.dp))
                            }
                        }
                        Pill(onClick = vm::calibrate) {
                            Text(
                                if (state.calibrated) "Eye level ✓" else "Set eye level",
                                color = if (state.calibrated) Palette.Good else Palette.Warn, fontSize = 14.sp,
                                fontWeight = FontWeight.Medium, maxLines = 1,
                            )
                        }
                    }
                }
            }
            val controls = state.lock?.controls ?: state.camera?.controls
            val lock = state.lock
            if (state.recording && lock != null) Pill {
                LockSummary(lock.controls, lock.controls.firstOrNull { it.key == "AE" }?.value.orEmpty())
            } else if (controls != null) Pill {
                Row(horizontalArrangement = Arrangement.spacedBy(12.dp), verticalAlignment = Alignment.CenterVertically) {
                    controls.forEach { LockChip(it, metering) }
                }
            }
            Box(Modifier.weight(1f), contentAlignment = Alignment.CenterEnd) {
                Row(horizontalArrangement = Arrangement.spacedBy(8.dp), verticalAlignment = Alignment.CenterVertically) {
                    if (state.recording && Issue.DARK in live.issues) Badge("Low light", Palette.Warn)
                    if (state.sideViews) Badge(WalkGuide.SIDE, Palette.Accent)
                    if (state.recording && state.plan.mode != LightMode.NORMAL) Badge(state.plan.label, Palette.Accent)
                    if (!state.recording && !metering && !checking) Pill(onClick = vm::openSettings) {
                        Row(verticalAlignment = Alignment.CenterVertically) {
                            Icon(Icons.Rounded.Tune, "Settings", tint = Color.White, modifier = Modifier.size(15.dp))
                            Spacer(Modifier.width(6.dp))
                            Text("${state.resolution.label} · ${state.plan.label}", color = Color.White, fontSize = 13.sp,
                                fontWeight = FontWeight.Medium, maxLines = 1)
                        }
                    }
                }
            }
        }

        Spacer(Modifier.height(10.dp))

        // ------------------------------------------------------------ three columns: left rail | centre | right rail
        Row(Modifier.fillMaxWidth().weight(1f)) {
            // left rail: doorway, then coverage at the bottom
            Column(Modifier.fillMaxHeight().width(120.dp), verticalArrangement = Arrangement.SpaceBetween) {
                if (state.recording) {
                    Box(Modifier.fillMaxWidth(), contentAlignment = Alignment.CenterStart) {
                        val row = live.debug
                        if (state.debug && row != null) DebugOverlay(row) else DoorwayButton(live.doorwayHold, vm::markDoorway)
                    }
                    val recovery = live.recoveryView
                    if (recovery != null && !state.returning) {
                        val image = remember(recovery) { vm.ghostOf(recovery) }
                        val angle = state.camera?.takeIf { it.analysisStream }?.orientationHint ?: 0
                        Column(
                            Modifier.fillMaxWidth().clip(RoundedCornerShape(12.dp)).background(Palette.PanelSolid)
                                .border(1.5.dp, Palette.Warn, RoundedCornerShape(12.dp)).clickable(onClick = vm::skipRecovery),
                            horizontalAlignment = Alignment.CenterHorizontally,
                        ) {
                            Image(image, "Last clear view", Modifier.fillMaxWidth().aspectRatio(16f / 9f).rotate(angle.toFloat()),
                                contentScale = ContentScale.Fit)
                            Text("Skip", color = Palette.Text, fontSize = 13.sp, fontWeight = FontWeight.Medium,
                                modifier = Modifier.padding(vertical = 5.dp))
                        }
                    } else Column {
                        CoverageDial(live.coverage, live.headingSector, live.band, size = 84.dp)
                        Spacer(Modifier.height(6.dp))
                        Text(coverageLabel(live.coverage), color = Color.White.copy(alpha = 0.8f), fontSize = 12.sp,
                            fontWeight = FontWeight.Medium, lineHeight = 15.sp, maxLines = 3)
                    }
                }
            }

            // centre: warnings at the top, the one coaching line at the bottom
            Column(
                Modifier.weight(1f).fillMaxHeight().padding(horizontal = 12.dp),
                horizontalAlignment = Alignment.CenterHorizontally,
                verticalArrangement = Arrangement.SpaceBetween,
            ) {
                Column(horizontalAlignment = Alignment.CenterHorizontally) {
                    live.alarm?.let { alarm ->
                        Column(
                            Modifier.clip(RoundedCornerShape(16.dp)).background(Palette.Bad).padding(horizontal = 20.dp, vertical = 10.dp),
                            horizontalAlignment = Alignment.CenterHorizontally,
                        ) {
                            Text("⚠  $alarm", color = Color.White, fontSize = 18.sp, fontWeight = FontWeight.Bold, textAlign = TextAlign.Center)
                            Text("Stop and film this part again", color = Color.White, fontSize = 13.sp)
                        }
                    }
                    // Exposure values and camera refusals only before the take: the verdict screen lists them all.
                    if (live.alarm == null && !state.recording) {
                        val values = state.lock?.controls?.mapNotNull { c -> c.value.takeIf { it.isNotEmpty() } }.orEmpty()
                        if (values.isNotEmpty() && metering) Text(values.joinToString("  ·  "), color = dim, fontSize = 11.sp)
                        (state.settingsNote ?: notice(state))?.let {
                            Text(it, color = Palette.Warn, fontSize = 12.sp, textAlign = TextAlign.Center, maxLines = 2,
                                overflow = TextOverflow.Ellipsis, modifier = Modifier.padding(top = 4.dp).clip(RoundedCornerShape(12.dp))
                                    .background(Color.Black.copy(alpha = 0.45f)).padding(horizontal = 12.dp, vertical = 6.dp))
                        }
                    }
                }
                val coach = when {
                    metering -> Coach(CoachLevel.INFO, "Metering", "Point across the room and hold steady")
                    state.lightCheck == LightCheck.AIM -> Coach(CoachLevel.GOOD, "Light checked", "Face where you want to start and hold steady")
                    checking && live.turnDegS > Rules.LIGHT_CHECK_FAST_TURN -> Coach(CoachLevel.WARN, "A little slower", "The camera needs a moment to read each side")
                    checking -> Coach(CoachLevel.INFO, "Turn once around the room", "Reading the light on every side. Tap record to skip")
                    else -> live.coach
                }
                val progress = when {
                    metering -> meterProgress
                    checking -> (state.lightDirections.toFloat() / Rules.LIGHT_CHECK_DIRECTIONS).coerceIn(0f, 1f)
                    state.returning -> if (live.loopClosed) 1f else live.loopStrength
                    state.recording -> live.passProgress
                    else -> null
                }
                CoachPill(coach, Modifier.widthIn(max = 560.dp), progress)
            }

            // right rail: quality, record, turning speed, file size
            Column(
                Modifier.fillMaxHeight().width(96.dp),
                horizontalAlignment = Alignment.CenterHorizontally,
                verticalArrangement = Arrangement.SpaceBetween,
            ) {
                QualityRing(live.liveScore, visible = state.recording && live.recoveryView == null)
                RecordButton(
                    recording = state.recording, busy = state.starting || state.saving,
                    enabled = state.camera != null && state.error == null,
                    onClick = { if (state.recording) vm.requestStop() else vm.startRecording() },
                )
                Column(horizontalAlignment = Alignment.CenterHorizontally) {
                    if (state.recording) {
                        TurnMeter(live.turnDegS, live.turnTarget, live.turnFast)
                        Spacer(Modifier.height(8.dp))
                    }
                    Text(
                        if (state.recording) sizeLabel(state.bytes, state.part) else "${state.freeMinutes} min free",
                        color = if (!state.recording && state.freeBytes < vm.spec.minFreeBytes) Palette.Bad else dim,
                        fontSize = 11.sp, maxLines = 1,
                    )
                }
            }
        }
    }
}

/** The first thing the phone refused, shown under the chips before recording (all of them are on the verdict screen). */
private fun notice(state: UiState): String? {
    val notes = state.lock?.notes ?: state.camera?.controls?.filter { it.state != LockState.READY }?.mapNotNull(Control::note).orEmpty()
    if (notes.isEmpty()) return null
    return notes.first()
}

private fun sizeLabel(bytes: Long, part: Int) =
    "%.2f GB".format(bytes / 1e9) + if (part > 1) " · part $part" else ""

@Composable
private fun Dialog(content: @Composable () -> Unit) {
    Box(
        Modifier.fillMaxSize().background(Color.Black.copy(alpha = 0.6f)).clickable(enabled = false) {},
        contentAlignment = Alignment.Center,
    ) {
        Column(
            Modifier.widthIn(max = 460.dp).clip(RoundedCornerShape(22.dp)).background(Palette.PanelSolid).padding(22.dp),
        ) { content() }
    }
}

@Composable
fun PermissionScreen(onRequest: () -> Unit) {
    Box(Modifier.fillMaxSize().background(Palette.Ink), contentAlignment = Alignment.Center) {
        Column(horizontalAlignment = Alignment.CenterHorizontally) {
            Text("Namma Capture needs the camera", color = Palette.Text, fontSize = 20.sp, fontWeight = FontWeight.SemiBold)
            Spacer(Modifier.height(6.dp))
            Text("Everything stays on this phone: no network, no accounts.", color = Palette.Muted, fontSize = 14.sp)
            Spacer(Modifier.height(18.dp))
            Button(onClick = onRequest, colors = ButtonDefaults.buttonColors(containerColor = Palette.Accent)) { Text("Allow camera") }
        }
    }
}
