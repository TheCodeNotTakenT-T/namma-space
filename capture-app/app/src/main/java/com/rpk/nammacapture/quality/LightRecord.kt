package com.rpk.nammacapture.quality

import com.rpk.nammacapture.camera.SurveyState
import com.rpk.nammacapture.settings.LightMode
import com.rpk.nammacapture.settings.Rules

/** One take, captured before Manual resets. Unknown readings stay null in JSON and empty in CSV. */
class LightRecord(mode: LightMode, survey: SurveyState, exposureNs: Long?, iso: Int?, fixed: Boolean?) {
    val fields: Map<String, Any?> = linkedMapOf(
        "light_mode" to mode.name.lowercase(),
        "directions_measured" to survey.count,
        "directions_total" to Rules.SECTORS,
        "direction_mask" to survey.mask, // bit 0 is the first 30 degrees of the rotation sensor's coordinate system
        "exposure_ns" to exposureNs?.takeIf { it > 0 },
        "iso" to iso?.takeIf { it > 0 },
        "exposure_source" to fixed?.let { if (it) "app" else "camera" },
        "skip_reason" to survey.skip?.name?.lowercase(),
    )

    fun appendToLog(previous: String, clipFields: List<String>): String = buildString {
        val old = "clip,files,recorded_at,duration_s,verdict,score,device,notes"
        val header = old + "," + fields.keys.joinToString(",")
        when (previous.substringBefore('\n').trimEnd('\r')) {
            "" -> appendLine(header)
            old -> {
                // Earlier logs had one physical line per take. Keep those rows and column positions.
                appendLine(header)
                previous.lineSequence().drop(1).filter { it.isNotEmpty() }.forEach {
                    append(it).appendLine(",".repeat(fields.size))
                }
            }
            header -> appendLine(previous.trimEnd('\r', '\n'))
            else -> error("Unrecognised capture log header")
        }
        appendLine((clipFields + fields.values.map { it?.toString().orEmpty() }).joinToString(",") {
            if (it.any { ch -> ch in ",\"\r\n" }) "\"" + it.replace("\"", "\"\"") + "\"" else it
        })
    }
}
