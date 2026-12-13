package com.rpk.nammacapture.storage

import android.content.ContentValues
import android.content.Context
import android.net.Uri
import android.os.Environment
import android.provider.MediaStore
import com.rpk.nammacapture.BuildConfig
import java.io.IOException

/**
 * Where everything is saved: Download/NammaCapture/<clip>/ holds the clip's video files, its timeline CSV and its
 * report, side by side (Android keeps CSV and JSON out of Movies/, so Download/ is the one folder that takes all three).
 * Download/NammaCapture/capture_log.csv lists every clip. On a laptop: phone storage > Download > NammaCapture.
 */
object SharedFiles {
    // A preview starts numbering at R01 too. Keep its recordings and reports out of the original app's folder.
    private val root = if (BuildConfig.DEBUG) "NammaLight" else "NammaCapture"

    fun folder(clip: String? = null): String = "${Environment.DIRECTORY_DOWNLOADS}/$root" + (clip?.let { "/$it" } ?: "")

    private fun collection(): Uri = MediaStore.Downloads.getContentUri(MediaStore.VOLUME_EXTERNAL_PRIMARY)

    /** A new file, hidden from other apps until [publish]. */
    fun create(context: Context, folder: String, name: String, mime: String): Uri {
        val values = ContentValues().apply {
            put(MediaStore.MediaColumns.DISPLAY_NAME, name)
            put(MediaStore.MediaColumns.MIME_TYPE, mime)
            put(MediaStore.MediaColumns.RELATIVE_PATH, folder)
            put(MediaStore.MediaColumns.IS_PENDING, 1)
        }
        return context.contentResolver.insert(collection(), values) ?: throw IOException("Could not create $folder/$name")
    }

    fun publish(context: Context, uri: Uri) {
        context.contentResolver.update(uri, ContentValues().apply { put(MediaStore.MediaColumns.IS_PENDING, 0) }, null, null)
    }

    fun delete(context: Context, uri: Uri) {
        runCatching { context.contentResolver.delete(uri, null, null) }
    }

    /** The name the file actually got (MediaStore adds " (1)" when the name is taken). */
    fun displayName(context: Context, uri: Uri, fallback: String): String =
        runCatching {
            context.contentResolver.query(uri, arrayOf(MediaStore.MediaColumns.DISPLAY_NAME), null, null, null)?.use { c ->
                if (c.moveToFirst()) c.getString(0) else null
            }
        }.getOrNull() ?: fallback

    /** Creates or overwrites one of this app's text files. */
    fun writeText(context: Context, folder: String, name: String, mime: String, text: String) {
        val resolver = context.contentResolver
        var uri: Uri? = null
        resolver.query(
            collection(), arrayOf(MediaStore.MediaColumns._ID),
            "${MediaStore.MediaColumns.RELATIVE_PATH}=? AND ${MediaStore.MediaColumns.DISPLAY_NAME}=?",
            arrayOf("$folder/", name), null,
        )?.use { c -> if (c.moveToFirst()) uri = Uri.withAppendedPath(collection(), c.getLong(0).toString()) }
        val target = uri ?: create(context, folder, name, mime)
        val stream = resolver.openOutputStream(target, "wt") ?: throw IOException("Could not write $folder/$name")
        stream.use { it.write(text.toByteArray()) }
        if (uri == null) publish(context, target)
    }
}
