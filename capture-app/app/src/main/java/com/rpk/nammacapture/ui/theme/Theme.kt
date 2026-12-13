package com.rpk.nammacapture.ui.theme

import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.darkColorScheme
import androidx.compose.runtime.Composable
import androidx.compose.ui.graphics.Color
import com.rpk.nammacapture.quality.CoachLevel

object Palette {
    val Ink = Color(0xFF0B0E12)
    val Panel = Color(0xCC12161B)        // translucent panels over the preview
    val PanelSolid = Color(0xFF151A20)
    val Line = Color(0x33FFFFFF)
    val Text = Color(0xFFF2F4F7)
    val Muted = Color(0xFF9AA4B2)
    val Accent = Color(0xFF4FC3F7)
    val Good = Color(0xFF4ADE80)
    val Warn = Color(0xFFFBBF24)
    val Bad = Color(0xFFF87171)
    val Record = Color(0xFFFF3B30)

    fun level(level: CoachLevel) = when (level) {
        CoachLevel.GOOD -> Good
        CoachLevel.INFO -> Accent
        CoachLevel.WARN -> Warn
        CoachLevel.BAD -> Bad
    }

    fun score(score: Int) = when {
        score >= com.rpk.nammacapture.settings.Rules.QUALITY_GOOD -> Good
        score >= 60 -> Warn
        else -> Bad
    }
}

@Composable
fun NammaTheme(content: @Composable () -> Unit) {
    MaterialTheme(
        colorScheme = darkColorScheme(
            primary = Palette.Accent,
            onPrimary = Palette.Ink,
            background = Palette.Ink,
            surface = Palette.PanelSolid,
            onSurface = Palette.Text,
            onBackground = Palette.Text,
            error = Palette.Bad,
        ),
        content = content,
    )
}
