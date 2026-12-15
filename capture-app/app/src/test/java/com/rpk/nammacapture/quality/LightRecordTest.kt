package com.rpk.nammacapture.quality

import com.rpk.nammacapture.camera.Phase
import com.rpk.nammacapture.camera.SkipReason
import com.rpk.nammacapture.camera.SurveyState
import com.rpk.nammacapture.settings.LightMode
import org.junit.Assert.*
import org.junit.Test

class LightRecordTest {
    private val clip = listOf("R01", "R01.mp4", "today", "20.0", "good", "95", "phone", "")
    private val complete = LightRecord(LightMode.NORMAL, SurveyState(Phase.METERING, 4095), 10_000_000L, 2776, true)

    @Test fun fullCheckUsesTheSameFieldsInBothFiles() {
        val lines = complete.appendToLog("", clip).trimEnd().lines()
        assertEquals(2, lines.size)
        assertEquals(complete.fields.keys.toList(), lines[0].split(',').drop(8))
        assertEquals("normal,12,12,4095,10000000,2776,app,", lines[1].split(',').drop(8).joinToString(","))
        assertEquals(12, complete.fields["directions_measured"])
        assertEquals(2776, complete.fields["iso"])
        assertEquals(10_000_000L, complete.fields["exposure_ns"])
        assertNull(complete.fields["skip_reason"])
    }

    @Test fun everySkipHasAReasonAndPartialChecksKeepTheirHeadings() {
        for (reason in SkipReason.entries) {
            val manual = reason == SkipReason.MANUAL
            val record = LightRecord(if (manual) LightMode.MANUAL else LightMode.NORMAL,
                SurveyState(Phase.METERING, if (reason == SkipReason.USER) 33 else 0, skip = reason),
                if (manual) 10_000_000L else 0L, if (manual) 1600 else 0, manual)
            val line = record.appendToLog("", clip).trimEnd()
            assertTrue(line.endsWith("," + reason.name.lowercase()))
            assertEquals(reason.name.lowercase(), record.fields["skip_reason"])
            when (reason) {
                SkipReason.MANUAL -> assertTrue(line.endsWith("manual,0,12,0,10000000,1600,app,manual"))
                SkipReason.USER -> assertTrue(line.endsWith("normal,2,12,33,,,camera,user"))
                else -> {
                    assertNull(record.fields["exposure_ns"])
                    assertNull(record.fields["iso"])
                }
            }
        }
    }

    @Test fun keepsExistingRowsAndEscapesNamesWithoutAddingHeaders() {
        val old = "clip,files,recorded_at,duration_s,verdict,score,device,notes\r\n"
        val row = "R00,R00.mp4,yesterday,10,good,85,phone,\"one, two\""
        val first = complete.appendToLog(old + row + "\r\n", clip)
        val all = complete.appendToLog(first, clip.take(6) + listOf("Phone, \"Max\"", "ok")).trimEnd().lines()
        assertEquals(4, all.size)
        assertEquals(row + ",".repeat(8), all[1])
        assertEquals(16, all[2].split(',').size)
        assertTrue(all[3].contains("\"Phone, \"\"Max\"\"\",ok,"))
    }
}
