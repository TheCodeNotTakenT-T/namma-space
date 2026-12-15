package com.rpk.nammacapture.quality

import com.rpk.nammacapture.camera.*
import org.junit.Assert.assertTrue
import org.junit.Assume.assumeTrue
import org.junit.Test

/** Conservative host font check using the available area *after* insets.
 * This cannot substitute for a physical device running Compose. */
class InstructionFitTest {
    // Android's compile classpath excludes desktop fonts. Use the host JDK only in this test.
    private val fontClass = Class.forName("java.awt.Font")
    private val context = Class.forName("java.awt.font.FontRenderContext")
    private val metrics = context.getConstructor(Class.forName("java.awt.geom.AffineTransform"),
        Boolean::class.javaPrimitiveType, Boolean::class.javaPrimitiveType).newInstance(null, true, true)
    private val bounds = fontClass.getMethod("getStringBounds", String::class.java, context)
    private val widthOf = Class.forName("java.awt.geom.Rectangle2D").getMethod("getWidth")

    private fun lines(text: String, width: Int, bold: Boolean): Int {
        if (text.isBlank()) return 0
        val font = fontClass.getConstructor(String::class.java, Integer.TYPE, Integer.TYPE)
            .newInstance("Dialog", if (bold) 1 else 0, if (bold) 17 else 16)
        fun size(s: String) = widthOf.invoke(bounds.invoke(font, s, metrics)) as Double
        var count = 1
        var line = ""
        for (word in text.split(" ")) {
            assertTrue(word, size(word) <= width)
            val plus = if (line == "") word else "$line $word"
            if (size(plus) > width) {
                line = word
                count++
            } else line = plus
        }
        return count
    }

    @Test fun actionAndInstructionFitOnLandscapePhones() {
        // Measured with the developer machine's desktop font; CI's Linux fallback font is wider, so skip there.
        assumeTrue(System.getenv("CI") == null)
        val startup = SkipReason.entries.map { SurveyState(Phase.READY, skip = it).coach() } +
            listOf(SurveyState(Phase.WAIT).coach(), SurveyState(Phase.TURN).coach(),
                SurveyState(Phase.TURN, mask = 1023, sector = 9).coach(), SurveyState(Phase.READY, mask = 4095).coach(),
                Coach(CoachLevel.WARN, "Manual skips the light check", "1/100 s · ISO 6400 · Use Normal for a room check."))
        val recording = Issue.entries.map { Coach(CoachLevel.WARN, it.title, it.fix.replace("{q}", "20")) } +
            listOf(Coach(CoachLevel.INFO, WalkGuide.SIDE, WalkGuide.ACROSS),
                Coach(CoachLevel.INFO, WalkGuide.CLOSE, WalkGuide.PASS), Coach(CoachLevel.INFO, WalkGuide.BACK,
                    "Line up with the faint starting view"))
        for ((width, height) in listOf(480 to 270, 640 to 320, 880 to 392)) {
            val compact = width < 600 || height < 330
            val available = height - 16 - 48 - 8
            for ((cues, filming) in listOf(startup to false, recording to true)) {
                val content = width - (if (compact) 16+88 else 32+102) -
                    (if (!filming) 0 else if (compact) 92 else 120) - 16 - 32
                val used = cues.maxOf { c ->
                    18 + 10 + 20 * lines(c.title, content - 18, true) + 19 * lines(c.fix, content, false)
                }
                println("$width x $height recording=$filming maxHeight=$used available=$available")
                assertTrue("$used > $available", used <= available)
                if (!filming) for (reason in SkipReason.entries)
                    assertTrue(reason.cue, lines(reason.cue, content - 18, true) == 1)
            }
        }
    }
}
