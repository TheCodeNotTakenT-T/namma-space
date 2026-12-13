package com.rpk.nammacapture.quality

/** The analysis stream can outlast the recorder. A nonempty file may contain only the start of the walk. */
internal fun Assessment.withRecordingResult(saved: Boolean, interruption: String?): Assessment {
    val problem = when {
        !saved -> Finding(true, "No video was saved", interruption.orEmpty(), "Record the walk again")
        interruption != null -> Finding(true, "Recording stopped early", interruption,
            "Play the last file to check where it ends. Repeat the walk if anything is missing.")
        else -> return this
    }
    return copy(verdict = Verdict.REFILM, findings = listOf(problem) + findings)
}

/** Keep the room's walking order and save the new attempt in its own folder. */
internal fun retakeName(clip: String): String {
    val take = Regex("_take([0-9]{1,9})$").find(clip)
    val n = take?.groupValues?.get(1)?.toInt() ?: 1
    val suffix = "_take${n + 1}"
    return clip.removeSuffix(take?.value.orEmpty()).take(60 - suffix.length) + suffix
}
