package com.rpk.nammacapture.ui

import android.os.SystemClock
import androidx.compose.foundation.Image
import androidx.compose.foundation.verticalScroll
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.layout.BoxWithConstraints
import androidx.compose.foundation.layout.PaddingValues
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
import com.rpk.nammacapture.camera.Phase
import com.rpk.nammacapture.UiState
import com.rpk.nammacapture.quality.Coach
import com.rpk.nammacapture.quality.CoachLevel
import com.rpk.nammacapture.quality.Issue
import com.rpk.nammacapture.quality.QualityMonitor
import com.rpk.nammacapture.quality.WalkGuide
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
    val lightDone = state.survey.phase == Phase.READY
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
        if (state.recording && (state.returning || live.showStart) && ghost != null) {
            val angle = state.camera?.takeIf { it.analysisStream }?.orientationHint ?: 0
            Image(ghost, "Starting view", frame.alpha(if (state.returning) 0.38f else 0.26f).rotate(angle.toFloat()),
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
            Text("Hold the phone sideways at eye level. You'll tap Record separately when you're ready.",
                color = Palette.Muted, fontSize = 14.sp)
            Spacer(Modifier.height(16.dp))
            Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                Button(onClick = vm::calibrateAndStart, colors = ButtonDefaults.buttonColors(containerColor = Palette.Accent)) {
                    Text("Set eye level")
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
    val survey = state.survey
    val checking = survey.checking
    val manual = state.plan.mode == LightMode.MANUAL
    BoxWithConstraints(Modifier.fillMaxSize().windowInsetsPadding(WindowInsets.safeDrawing)) {
    val compact = maxWidth < 600.dp || maxHeight < 330.dp
    Column(Modifier.fillMaxSize().padding(horizontal = if (compact) 8.dp else 16.dp, vertical = 8.dp)) {
        Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(6.dp),
            verticalAlignment = Alignment.CenterVertically) {
            when {
                state.recording -> {
                    Pill { RecTimer(clock(live.elapsedSec)) }
                    if ((state.returning || live.showStart) && state.ghost != null) Pill(onClick = vm::hideStart) {
                        Text("Hide start", color = Palette.Accent, fontSize = 14.sp)
                    } else if (!compact) state.lock?.let { lock ->
                        Pill { LockSummary(lock.controls, lock.controls.firstOrNull { it.key == "AE" }?.value.orEmpty()) }
                    }
                    Spacer(Modifier.weight(1f))
                }
                state.starting -> Spacer(Modifier.weight(1f))
                checking -> {
                    Pill(onClick = vm::cancelLightCheck) { Text("Cancel", color = Color.White, fontSize = 14.sp) }
                    Spacer(Modifier.weight(1f))
                }
                else -> {
                    Box(Modifier.weight(1f)) {
                        Pill(onClick = onRename) {
                            Row(verticalAlignment = Alignment.CenterVertically) {
                                Icon(Icons.Rounded.Edit, "Rename", tint = dim, modifier = Modifier.size(14.dp))
                                Spacer(Modifier.width(5.dp))
                                Text(state.clipName, color = Color.White, fontSize = 13.sp, maxLines = 1,
                                    overflow = TextOverflow.Ellipsis)
                            }
                        }
                    }
                    if (!compact && state.hasBarometer) Pill(onClick = vm::calibrate) {
                        Text(if (state.calibrated) "Eye level set" else "Set eye level",
                            color = if (state.calibrated) Palette.Good else Color.White, fontSize = 13.sp)
                    }
                }
            }
            if (state.sideViews && !compact) Badge(WalkGuide.SIDE, Palette.Accent)
            if (state.recording || state.starting || checking) {
                Badge(state.plan.mode.label, if (manual) Palette.Warn else Palette.Accent)
            } else {
                Pill(onClick = vm::openSettings) {
                    Row(verticalAlignment = Alignment.CenterVertically) {
                        Icon(Icons.Rounded.Tune, "Settings", tint = Color.White, modifier = Modifier.size(15.dp))
                        Spacer(Modifier.width(6.dp))
                        Text(if (compact) state.plan.mode.label else "${state.resolution.label} · ${state.plan.label}",
                            color = if (manual) Palette.Warn else Color.White, fontSize = 14.sp, fontWeight = FontWeight.SemiBold)
                    }
                }
            }
            if (!state.recording && !state.starting && state.plan.mode != LightMode.NORMAL) {
                Pill(onClick = vm::useNormal) {
                    Text("Use Normal", color = Palette.Accent, fontSize = 14.sp, fontWeight = FontWeight.SemiBold)
                }
            }
        }

        Spacer(Modifier.height(8.dp))

        // ------------------------------------------------------------ three columns: left rail | centre | right rail
        Row(Modifier.fillMaxWidth().weight(1f)) {
            // left rail: doorway, then coverage at the bottom
            if (state.recording) Column(Modifier.fillMaxHeight().width(if (compact) 92.dp else 120.dp),
                verticalArrangement = Arrangement.SpaceBetween) {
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
                        CoverageDial(live.coverage, live.headingSector, live.band, size = if (compact) 60.dp else 84.dp)
                        Spacer(Modifier.height(6.dp))
                        Text(coverageLabel(live.coverage), color = Color.White.copy(alpha = 0.8f), fontSize = 12.sp,
                            fontWeight = FontWeight.Medium, lineHeight = 15.sp, maxLines = 3)
                    }
            }

            // Reserve the centre for exactly one instruction. Before recording it also gets the left rail.
            Column(
                Modifier.weight(1f).fillMaxHeight().padding(horizontal = 8.dp),
                horizontalAlignment = Alignment.CenterHorizontally,
                verticalArrangement = Arrangement.Bottom,
            ) {
                val coach = when {
                    state.starting -> Coach(CoachLevel.INFO, "Hold still at your start", "Setting exposure and focus")
                    checking -> survey.coach()
                    !state.recording && manual -> Coach(CoachLevel.WARN, "Manual skips the light check",
                        "${state.plan.shutter.label} s · ISO ${state.plan.iso} · Use Normal for a room check.")
                    !state.recording && state.settingsNote != null -> Coach(CoachLevel.WARN, state.settingsNote)
                    else -> live.coach
                }
                val progress = when {
                    metering -> meterProgress
                    state.returning -> if (live.loopClosed) 1f else live.loopStrength
                    state.recording -> live.passProgress
                    else -> null
                }
                CoachPill(coach, Modifier.widthIn(max = 560.dp), progress)
            }

            Column(
                Modifier.fillMaxHeight().width(if (compact) 88.dp else 102.dp),
                horizontalAlignment = Alignment.CenterHorizontally,
                verticalArrangement = Arrangement.SpaceBetween,
            ) {
                if (state.recording) QualityRing(live.liveScore, visible = live.recoveryView == null,
                    size = if (compact) 48.dp else 66.dp) else Spacer(Modifier.height(0.dp))
                when {
                    state.recording || state.starting -> RecordButton(
                        recording = state.recording, busy = state.starting || state.saving,
                        enabled = state.error == null, onClick = vm::requestStop)
                    survey.phase == Phase.READY -> Button(
                        onClick = vm::confirmStart, colors = ButtonDefaults.buttonColors(containerColor = Palette.Record),
                        contentPadding = PaddingValues(horizontal = 10.dp, vertical = 15.dp)
                    ) { Text("Record", color = Color.White, fontSize = 15.sp, fontWeight = FontWeight.Bold) }
                    survey.phase == Phase.TURN -> Pill(onClick = vm::skipCheck) {
                        Text("Skip", fontSize = 14.sp, color = Color.White)
                    }
                    survey.phase == Phase.WAIT -> CircularProgressIndicator(Modifier.size(26.dp), color = Palette.Accent)
                    else -> Button(onClick = vm::startRecording, enabled = state.camera != null && state.error == null,
                        contentPadding = PaddingValues(horizontal = 8.dp, vertical = 14.dp),
                        colors = ButtonDefaults.buttonColors(containerColor = Palette.Accent)) {
                        Text(if (manual) "Set start" else "Check light", fontSize = 13.sp, fontWeight = FontWeight.SemiBold)
                    }
                }
                Column(horizontalAlignment = Alignment.CenterHorizontally) {
                    if (state.recording) {
                        TurnMeter(live.turnDegS, live.turnTarget, live.turnFast)
                        Spacer(Modifier.height(4.dp))
                    }
                    Text(if (state.recording) sizeLabel(state.bytes, state.part) else "${state.freeMinutes} min free",
                        color = if (!state.recording && state.freeBytes < vm.spec.minFreeBytes) Palette.Bad else dim,
                        fontSize = 11.sp)
                }
            }
        }
    }
    }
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
            Modifier.windowInsetsPadding(WindowInsets.safeDrawing).widthIn(max = 460.dp).verticalScroll(rememberScrollState()).clip(RoundedCornerShape(22.dp)).background(Palette.PanelSolid).padding(22.dp),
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
