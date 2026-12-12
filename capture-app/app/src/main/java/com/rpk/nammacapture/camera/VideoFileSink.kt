package com.rpk.nammacapture.camera

import android.content.Context
import android.net.Uri
import android.os.ParcelFileDescriptor
import com.rpk.nammacapture.storage.SharedFiles
import java.io.IOException

/**
 * The MP4 files of one clip, written straight into Download/NammaCapture/<clip>/ (next to the clip's timeline and report):
 * the original files, never re-encoded, ready to copy. The first part is <clip>.mp4; when a file nears the 4 GB limit the
 * recording continues seamlessly into <clip>_p02.mp4, <clip>_p03.mp4 ... which sort after it, so the pipeline joins them.
 */
class VideoFileSink(private val context: Context, val clipName: String) {
    class Part(val index: Int, val name: String, val uri: Uri, val pfd: ParcelFileDescriptor)
    data class SavedFile(val name: String, val uri: Uri, val bytes: Long, val folder: String)

    val folder = SharedFiles.folder(clipName)
    private var count = 0
    private val saved = mutableListOf<SavedFile>()

    fun newPart(): Part {
        val index = ++count
        val name = if (index == 1) "$clipName.mp4" else "${clipName}_p%02d.mp4".format(index)
        val uri = SharedFiles.create(context, folder, name, "video/mp4")
        val pfd = context.contentResolver.openFileDescriptor(uri, "rw") ?: throw IOException("Could not open $name for writing")
        return Part(index, name, uri, pfd)
    }

    fun bytes(part: Part?): Long = part?.let { runCatching { it.pfd.statSize }.getOrDefault(0L) } ?: 0L

    /** Closes a finished part and publishes it; an empty part is deleted. */
    fun finish(part: Part): SavedFile? {
        val bytes = bytes(part)
        runCatching { part.pfd.close() }
        if (bytes <= 0L) {
            SharedFiles.delete(context, part.uri)
            return null
        }
        SharedFiles.publish(context, part.uri)
        return SavedFile(SharedFiles.displayName(context, part.uri, part.name), part.uri, bytes, folder).also { saved += it }
    }

    fun saved(): List<SavedFile> = saved.toList()
}
