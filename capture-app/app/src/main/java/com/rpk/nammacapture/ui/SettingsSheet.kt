package com.rpk.nammacapture.ui

import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxHeight
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.Switch
import androidx.compose.material3.SwitchDefaults
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.alpha
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.rpk.nammacapture.settings.ExposurePlan
import com.rpk.nammacapture.settings.LightMode
import com.rpk.nammacapture.quality.WalkGuide
import com.rpk.nammacapture.settings.MANUAL_ISOS
import com.rpk.nammacapture.settings.ManualShutter
import com.rpk.nammacapture.settings.Resolution
import com.rpk.nammacapture.ui.theme.Palette

/**
 * Settings for the next take: Light (how the exposure is locked), video size and the debug numbers. Every choice is
 * one the pipeline can use; the recommended defaults are marked. Opened only between takes.
 */
@Composable
fun SettingsSheet(
    sideViews: Boolean,
    onSideViews: (Boolean) -> Unit,
    plan: ExposurePlan,
    resolution: Resolution,
    supports4k: Boolean,
    debug: Boolean,
    note: String?,
    onPlan: (ExposurePlan) -> Unit,
    onResolution: (Resolution) -> Unit,
    onDebug: () -> Unit,
    onClose: () -> Unit,
) {
    Box(
        Modifier.fillMaxSize().background(Color.Black.copy(alpha = 0.6f)).clickable(onClick = onClose),
        contentAlignment = Alignment.Center,
    ) {
        Column(
            Modifier.widthIn(max = 620.dp).fillMaxHeight(0.92f).clip(RoundedCornerShape(22.dp)).background(Palette.PanelSolid)
                .clickable(enabled = false) {}.padding(horizontal = 22.dp, vertical = 18.dp),
        ) {
            Column(Modifier.weight(1f).verticalScroll(rememberScrollState()), verticalArrangement = Arrangement.spacedBy(10.dp)) {
                Section("Light")
                Text("Normal checks the room before locking the exposure.", color = Palette.Muted, fontSize = 12.sp)
                LightMode.entries.forEach { mode ->
                    Option(
                        title = mode.label, detail = mode.blurb, selected = plan.mode == mode,
                        tag = if (mode == LightMode.NORMAL) "Default" else null,
                    ) { onPlan(plan.copy(mode = mode)) }
                }
                if (plan.mode == LightMode.MANUAL) {
                    Text("Shutter", color = Palette.Text, fontSize = 13.sp, fontWeight = FontWeight.SemiBold)
                    Row(Modifier.horizontalScroll(rememberScrollState()), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                        ManualShutter.entries.forEach { s ->
                            Chip("${s.label} s", s.note, plan.shutter == s, warn = s.periods == 0) { onPlan(plan.copy(shutter = s)) }
                        }
                    }
                    Text("ISO", color = Palette.Text, fontSize = 13.sp, fontWeight = FontWeight.SemiBold)
                    Row(Modifier.horizontalScroll(rememberScrollState()), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                        MANUAL_ISOS.forEach { iso ->
                            Chip("$iso", if (iso > 3200) "noisy" else if (iso == 1600) "balanced" else null, plan.iso == iso, warn = iso > 3200) {
                                onPlan(plan.copy(iso = iso))
                            }
                        }
                    }
                    Text("At 50 Hz lights 1/100 s and 1/50 s stay flicker-free (1/120 s and 1/60 s are used at 60 Hz).",
                        color = Palette.Muted, fontSize = 12.sp)
                }

                Spacer(Modifier.height(4.dp))
                Section("Last 40 seconds before returning")
                Option(WalkGuide.CLOSE, WalkGuide.PASS, !sideViews, "Default") { onSideViews(false) }
                Option(WalkGuide.SIDE, WalkGuide.ACROSS, sideViews, "Trial") { onSideViews(true) }
                Text(WalkGuide.SETUP, color = Palette.Muted, fontSize = 12.sp)
                Section("Video")
                Resolution.entries.forEach { r ->
                    val enabled = r == Resolution.FHD || supports4k
                    Option(
                        title = r.label, detail = if (enabled) r.blurb else "This phone's main lens does not record 4K at 30 fps.",
                        selected = resolution == r, tag = if (r == Resolution.FHD) "Recommended" else null, enabled = enabled,
                    ) { onResolution(r) }
                }

                Spacer(Modifier.height(4.dp))
                Section("Debug")
                Row(verticalAlignment = Alignment.CenterVertically) {
                    Column(Modifier.weight(1f)) {
                        Text("Live numbers on screen", color = Palette.Text, fontSize = 14.sp)
                        Text("Sharpness, corners, turning speed: for testing", color = Palette.Muted, fontSize = 12.sp)
                    }
                    Switch(checked = debug, onCheckedChange = { onDebug() },
                        colors = SwitchDefaults.colors(checkedTrackColor = Palette.Accent))
                }
                note?.let { Text(it, color = Palette.Warn, fontSize = 13.sp) }
            }
            Spacer(Modifier.height(12.dp))
            Button(onClick = onClose, modifier = Modifier.fillMaxWidth(), colors = ButtonDefaults.buttonColors(containerColor = Palette.Accent)) {
                Text("Done")
            }
        }
    }
}

@Composable
private fun Section(text: String) =
    Text(text.uppercase(), color = Palette.Muted, fontSize = 12.sp, fontWeight = FontWeight.SemiBold, letterSpacing = 1.2.sp)

@Composable
private fun Option(title: String, detail: String, selected: Boolean, tag: String? = null, enabled: Boolean = true, onClick: () -> Unit) {
    Row(
        Modifier.fillMaxWidth().alpha(if (enabled) 1f else 0.45f).clip(RoundedCornerShape(14.dp))
            .background(if (selected) Palette.Accent.copy(alpha = 0.14f) else Color.White.copy(alpha = 0.04f))
            .border(1.dp, if (selected) Palette.Accent else Color.Transparent, RoundedCornerShape(14.dp))
            .clickable(enabled = enabled, onClick = onClick).padding(horizontal = 14.dp, vertical = 10.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Box(
            Modifier.size(18.dp).clip(CircleShape).border(2.dp, if (selected) Palette.Accent else Palette.Muted, CircleShape),
            contentAlignment = Alignment.Center,
        ) { if (selected) Box(Modifier.size(9.dp).clip(CircleShape).background(Palette.Accent)) }
        Spacer(Modifier.width(12.dp))
        Column(Modifier.weight(1f)) {
            Row(verticalAlignment = Alignment.CenterVertically) {
                Text(title, color = Palette.Text, fontSize = 14.sp, fontWeight = FontWeight.SemiBold)
                tag?.let {
                    Spacer(Modifier.width(8.dp))
                    Text(it, color = Palette.Good, fontSize = 11.sp, fontWeight = FontWeight.SemiBold,
                        modifier = Modifier.clip(RoundedCornerShape(50)).background(Palette.Good.copy(alpha = 0.14f))
                            .padding(horizontal = 7.dp, vertical = 2.dp))
                }
            }
            Text(detail, color = Palette.Muted, fontSize = 12.sp)
        }
    }
}

@Composable
private fun Chip(label: String, note: String?, selected: Boolean, warn: Boolean = false, onClick: () -> Unit) {
    Column(
        Modifier.clip(RoundedCornerShape(12.dp))
            .background(if (selected) Palette.Accent.copy(alpha = 0.18f) else Color.White.copy(alpha = 0.05f))
            .border(1.dp, if (selected) Palette.Accent else Color.Transparent, RoundedCornerShape(12.dp))
            .clickable(onClick = onClick).padding(horizontal = 12.dp, vertical = 7.dp),
        horizontalAlignment = Alignment.CenterHorizontally,
    ) {
        Text(label, color = Palette.Text, fontSize = 13.sp, fontWeight = FontWeight.SemiBold)
        note?.let { Text(it, color = if (warn) Palette.Warn else Palette.Muted, fontSize = 10.sp) }
    }
}
