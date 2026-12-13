package com.rpk.nammacapture.ui

import androidx.compose.foundation.background
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.WindowInsets
import androidx.compose.foundation.layout.fillMaxHeight
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.safeDrawing
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.layout.windowInsetsPadding
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.rounded.Check
import androidx.compose.material.icons.rounded.PriorityHigh
import androidx.compose.material.icons.rounded.Replay
import androidx.compose.material3.Button
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.TextButton
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.Icon
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.rpk.nammacapture.CaptureOutcome
import com.rpk.nammacapture.camera.Control
import com.rpk.nammacapture.camera.LockState
import com.rpk.nammacapture.quality.Finding
import com.rpk.nammacapture.quality.Verdict
import com.rpk.nammacapture.quality.clock
import com.rpk.nammacapture.ui.theme.Palette

@Composable
fun VerdictScreen(outcome: CaptureOutcome, controls: List<Control>, onNewCapture: () -> Unit, onRefilm: () -> Unit,
                  onDiscard: () -> Unit) {
    val a = outcome.assessment
    val confirm = remember(outcome) { mutableStateOf(false) }
    val repeat = if (outcome.files.isEmpty()) "Try again" else "Keep and film again"
    if (confirm.value) AlertDialog(
        onDismissRequest = { confirm.value = false },
        title = { Text("Delete ${outcome.clip}?") },
        text = { Text("This permanently removes this take’s video and timeline from the phone. The report stays.") },
        confirmButton = { TextButton(onClick = onDiscard) { Text("Delete and film again") } },
        dismissButton = { TextButton(onClick = { confirm.value = false }) { Text("Cancel") } },
    )
    val (color, icon) = when (a.verdict) {
        Verdict.USABLE -> Palette.Good to Icons.Rounded.Check
        Verdict.WEAK_SPOTS -> Palette.Warn to Icons.Rounded.PriorityHigh
        Verdict.REFILM -> Palette.Bad to Icons.Rounded.Replay
    }
    Row(
        Modifier.fillMaxSize().background(Palette.Ink).windowInsetsPadding(WindowInsets.safeDrawing)
            .padding(horizontal = 28.dp, vertical = 20.dp),
        horizontalArrangement = Arrangement.spacedBy(32.dp),
    ) {
        // ------------------------------------------------------------ verdict
        Column(Modifier.weight(0.4f).fillMaxHeight().verticalScroll(rememberScrollState())) {
            Column {
                Box(Modifier.size(56.dp).clip(CircleShape).background(color), contentAlignment = Alignment.Center) {
                    Icon(icon, null, tint = Palette.Ink, modifier = Modifier.size(32.dp))
                }
                Spacer(Modifier.height(16.dp))
                Text(a.verdict.title, color = Palette.Text, fontSize = 30.sp, fontWeight = FontWeight.Bold, lineHeight = 34.sp)
                Spacer(Modifier.height(4.dp))
                Text(a.findings.firstOrNull { it.refilm }?.title ?: a.verdict.subtitle, color = Palette.Muted, fontSize = 15.sp)
                Spacer(Modifier.height(22.dp))
                Row(horizontalArrangement = Arrangement.spacedBy(28.dp)) {
                    Stat("${a.score}%", "clear footage", Palette.score(a.score))
                    Stat(clock(a.durationSec), "length", Palette.Text)
                    Stat("%.2f GB".format(outcome.files.sumOf { it.bytes } / 1e9), files(outcome), Palette.Text)
                }
            }
            Spacer(Modifier.height(16.dp))
            Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
                if (a.verdict == Verdict.REFILM) {
                    Button(onClick = onRefilm, modifier = Modifier.fillMaxWidth(),
                        colors = ButtonDefaults.buttonColors(containerColor = Palette.Accent)) { Text(repeat) }
                    OutlinedButton(onClick = onNewCapture, modifier = Modifier.fillMaxWidth()) { Text("Next clip", color = Palette.Text) }
                } else {
                    Button(onClick = onNewCapture, modifier = Modifier.fillMaxWidth(),
                        colors = ButtonDefaults.buttonColors(containerColor = Palette.Accent)) { Text("Next clip") }
                    OutlinedButton(onClick = onRefilm, modifier = Modifier.fillMaxWidth()) { Text(repeat, color = Palette.Text) }
                }
            }
        }

        // ------------------------------------------------------------ details
        val findings = a.findings.sortedByDescending { it.refilm }
        val tips = findings.map { it.fix }.filter { it.isNotEmpty() }.distinct().take(3)
        LazyColumn(Modifier.weight(0.6f).fillMaxHeight(), verticalArrangement = Arrangement.spacedBy(10.dp)) {
            if (findings.isEmpty()) {
                item { Heading("No weak spots") }
                item { Text("Sharp, steady, evenly lit, well covered, and the loop is closed.", color = Palette.Muted, fontSize = 14.sp) }
            } else {
                if (tips.isNotEmpty()) {
                    item { Heading("Next time") }
                    item { Tips(tips) }
                    item { Spacer(Modifier.height(4.dp)) }
                }
                item { Heading("What we found") }
                items(findings) { FindingRow(it) }
            }
            item { Spacer(Modifier.height(6.dp)); Heading("Coverage") }
            item { ChecklistRows(a.checklist) }
            if (controls.isNotEmpty()) {
                item { Spacer(Modifier.height(6.dp)); Heading("Camera") }
                if ("peak_white_pct" in a.numbers) item {
                    Text("Up to ${a.numbers["peak_white_pct"]}% white in one frame\n" +
                        "${a.numbers["dim_frames_pct"]}% of checked frames were dim",
                        color = Palette.Text, fontSize = 13.sp)
                }
                items(controls) { ControlRow(it) }
            }
            item { Spacer(Modifier.height(6.dp)); Heading("Saved on this phone") }
            item { SavedFiles(outcome) }
            if (outcome.files.isNotEmpty()) item {
                TextButton(onClick = { confirm.value = true }) { Text("Delete this take…", color = Palette.Bad) }
            }
        }
    }
}

private fun files(o: CaptureOutcome) = if (o.files.size == 1) o.files.first().name else "${o.files.size} files"

@Composable
private fun Heading(text: String) =
    Text(text.uppercase(), color = Palette.Muted, fontSize = 12.sp, fontWeight = FontWeight.SemiBold, letterSpacing = 1.2.sp)

@Composable
private fun Stat(value: String, label: String, color: Color) {
    Column {
        Text(value, color = color, fontSize = 22.sp, fontWeight = FontWeight.SemiBold)
        Text(label, color = Palette.Muted, fontSize = 12.sp)
    }
}

/** The few things to do differently, most important first: the one card worth reading before the next take. */
@Composable
private fun Tips(tips: List<String>) {
    Column(
        Modifier.fillMaxWidth().clip(RoundedCornerShape(16.dp)).background(Palette.Accent.copy(alpha = 0.12f)).padding(16.dp),
        verticalArrangement = Arrangement.spacedBy(8.dp),
    ) {
        tips.forEachIndexed { i, tip ->
            Row {
                Text("${i + 1}", color = Palette.Accent, fontSize = 14.sp, fontWeight = FontWeight.Bold, modifier = Modifier.width(22.dp))
                Text(tip, color = Palette.Text, fontSize = 14.sp)
            }
        }
    }
}

@Composable
private fun FindingRow(f: Finding) {
    val color = if (f.refilm) Palette.Bad else Palette.Warn
    Row(
        Modifier.fillMaxWidth().clip(RoundedCornerShape(14.dp)).background(Palette.PanelSolid).padding(horizontal = 14.dp, vertical = 12.dp),
        verticalAlignment = Alignment.Top,
    ) {
        Box(Modifier.padding(top = 6.dp).size(8.dp).clip(CircleShape).background(color))
        Spacer(Modifier.width(12.dp))
        Column(Modifier.weight(1f)) {
            Text(f.title, color = Palette.Text, fontSize = 14.sp, fontWeight = FontWeight.SemiBold)
            if (f.detail.isNotEmpty()) Text(f.detail, color = Palette.Muted, fontSize = 12.sp, maxLines = 2)
        }
        Spacer(Modifier.width(8.dp))
        Text(if (f.refilm) "Re-film" else "Minor", color = color, fontSize = 11.sp, fontWeight = FontWeight.SemiBold,
            modifier = Modifier.clip(RoundedCornerShape(50)).background(color.copy(alpha = 0.14f)).padding(horizontal = 8.dp, vertical = 3.dp))
    }
}

@Composable
private fun ControlRow(c: Control) {
    val color = when (c.state) {
        LockState.LOCKED -> Palette.Good
        LockState.LIMITED -> Palette.Warn
        LockState.REFUSED -> Palette.Bad
        LockState.READY -> Palette.Muted
    }
    val word = when (c.state) {
        LockState.LOCKED -> "locked"
        LockState.LIMITED -> "partly"
        LockState.REFUSED -> "refused"
        LockState.READY -> "auto"
    }
    Column {
        Row(verticalAlignment = Alignment.CenterVertically) {
            Text(c.key, color = Palette.Text, fontSize = 14.sp, fontWeight = FontWeight.SemiBold, modifier = Modifier.width(48.dp))
            Text(word, color = color, fontSize = 13.sp, modifier = Modifier.width(70.dp))
            Text(c.value, color = Palette.Muted, fontSize = 13.sp)
        }
        c.note?.let { Text(it, color = Palette.Muted, fontSize = 12.sp, modifier = Modifier.padding(start = 48.dp)) }
    }
}

/** Where the take is, and how to get it onto a laptop. */
@Composable
private fun SavedFiles(o: CaptureOutcome) {
    Column(
        Modifier.fillMaxWidth().clip(RoundedCornerShape(14.dp)).background(Palette.PanelSolid).padding(14.dp),
        verticalArrangement = Arrangement.spacedBy(4.dp),
    ) {
        Text("Internal storage › ${o.folder.replace("/", " › ")}", color = Palette.Text, fontSize = 14.sp, fontWeight = FontWeight.SemiBold)
        Spacer(Modifier.height(2.dp))
        o.files.forEach { FileLine(it.name, "video · %.2f GB".format(it.bytes / 1e9)) }
        o.timelineName?.let { FileLine(it, "timeline · ${o.timelineRows} rows, one per analysed frame") }
        if (o.reportName != null) {
            FileLine(o.reportName, "report · light check, verdict and camera locks")
            FileLine("../capture_log.csv", "one row per clip, including the light check")
        } else {
            Text("Report or log failed to save. Check free space.", color = Palette.Warn, fontSize = 13.sp)
        }
        Spacer(Modifier.height(6.dp))
        Text(
            "To copy to a laptop, connect a USB cable, choose \"File transfer\" and open the folder above.",
            color = Palette.Muted, fontSize = 12.sp,
        )
    }
}

@Composable
private fun FileLine(name: String, what: String) {
    Row(verticalAlignment = Alignment.CenterVertically) {
        Text(name, color = Palette.Text, fontSize = 13.sp, fontFamily = androidx.compose.ui.text.font.FontFamily.Monospace)
        Spacer(Modifier.width(10.dp))
        Text(what, color = Palette.Muted, fontSize = 12.sp)
    }
}
