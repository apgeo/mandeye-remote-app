package io.github.apgeo.scannerlink

import android.content.Context
import android.graphics.Bitmap
import android.graphics.BitmapFactory
import android.graphics.Matrix
import android.media.ExifInterface
import android.media.MediaPlayer
import android.media.MediaRecorder
import android.net.Uri
import android.os.Build
import android.os.SystemClock
import java.io.File
import java.io.IOException
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale

/** Pictures and voice notes of the marks, in the app's own folder. The app decides when they are removed, see src/attached.ts. */
object MediaFiles {
  private const val LONGEST_MS = 10 * 60_000
  private const val SHORTEST_MS = 500L
  private val NAME = Regex("[A-Za-z0-9-]{1,60}\\.(jpg|m4a)")

  private class Voice(val recorder: MediaRecorder, val part: File, val file: File, val began: Long) {
    @Volatile var endedMs = 0L // reached the longest time by itself
  }

  @Volatile private var voice: Voice? = null
  private var player: MediaPlayer? = null

  fun file(context: Context, name: String): File {
    require(NAME.matches(name)) { "Not a name of a picture or voice note" }
    return File(File(context.filesDir, "media").apply { mkdirs() }, name)
  }

  fun removeAll(context: Context, prefix: String) {
    require(prefix.isNotEmpty()) { "This would remove everything" }
    File(context.filesDir, "media").listFiles { f -> f.name.startsWith(prefix) }?.forEach { it.delete() }
  }

  /** How much smaller Android reads a picture: 1, 2, 4... A little less than wanted is fine, because a photo of 50 megapixels needs 200 MB when read whole. */
  fun sample(longest: Int, side: Int): Int = generateSequence(1) { it * 2 }.first { longest / (it * 2) < side * 0.9 }

  private fun read(source: File, sample: Int): Bitmap = try {
    BitmapFactory.decodeFile(source.path, BitmapFactory.Options().apply { inSampleSize = sample }) ?: throw IOException("This picture cannot be read.")
  } catch (e: OutOfMemoryError) {
    if (sample >= 16) throw e
    read(source, sample * 2)
  }

  /** Upright, not larger than wanted, and without what else the camera wrote into it, such as the place. @return bytes */
  fun keepPicture(context: Context, name: String, from: String, side: Int): Long {
    val source = File(Uri.parse(from).path ?: throw IOException("no picture"))
    val file = file(context, name)
    val part = File("$file.part")
    try {
      val picture = upright(source, side)
      part.outputStream().use { if (!picture.compress(Bitmap.CompressFormat.JPEG, 85, it)) throw IOException("The picture could not be stored.") }
      picture.recycle()
      ExifInterface(part.path).apply {
        setAttribute(ExifInterface.TAG_DATETIME, SimpleDateFormat("yyyy:MM:dd HH:mm:ss", Locale.US).format(Date()))
        saveAttributes()
      }
      if (!part.renameTo(file)) throw IOException("The picture could not be stored.")
    } finally {
      part.delete()
      source.delete()
    }
    return file.length()
  }

  private fun upright(source: File, side: Int): Bitmap {
    val turn = when (ExifInterface(source.path).getAttributeInt(ExifInterface.TAG_ORIENTATION, ExifInterface.ORIENTATION_NORMAL)) {
      ExifInterface.ORIENTATION_ROTATE_90 -> 90f
      ExifInterface.ORIENTATION_ROTATE_180 -> 180f
      ExifInterface.ORIENTATION_ROTATE_270 -> 270f
      else -> 0f
    }
    val size = BitmapFactory.Options().apply { inJustDecodeBounds = true }
    BitmapFactory.decodeFile(source.path, size)
    val read = read(source, sample(maxOf(size.outWidth, size.outHeight), side))
    val scale = minOf(1f, side.toFloat() / maxOf(read.width, read.height))
    val picture = Bitmap.createBitmap(read, 0, 0, read.width, read.height, Matrix().apply { postScale(scale, scale); postRotate(turn) }, true)
    if (picture !== read) read.recycle()
    return picture
  }

  /** Whether somebody is talking into this phone just now: then it must not sound. */
  val isTalking get() = voice?.let { it.endedMs == 0L } ?: false

  fun startVoice(context: Context, name: String) = startVoice(context, file(context, name), LONGEST_MS)

  @Synchronized fun startVoice(context: Context, file: File, longestMs: Int) {
    stopVoice()
    silence()
    val part = File("$file.part")
    @Suppress("DEPRECATION")
    val recorder = if (Build.VERSION.SDK_INT >= 31) MediaRecorder(context) else MediaRecorder()
    try {
      recorder.setAudioSource(MediaRecorder.AudioSource.MIC)
      recorder.setOutputFormat(MediaRecorder.OutputFormat.MPEG_4)
      recorder.setAudioEncoder(MediaRecorder.AudioEncoder.AAC)
      recorder.setAudioChannels(1)
      recorder.setAudioSamplingRate(44100)
      recorder.setAudioEncodingBitRate(64_000)
      recorder.setMaxDuration(longestMs)
      recorder.setOutputFile(part.path)
      recorder.prepare()
      recorder.start()
    } catch (e: Exception) {
      recorder.release()
      part.delete()
      throw e
    }
    val mine = Voice(recorder, part, file, SystemClock.elapsedRealtime())
    recorder.setOnInfoListener { _, what, _ -> if (what == MediaRecorder.MEDIA_RECORDER_INFO_MAX_DURATION_REACHED) mine.endedMs = SystemClock.elapsedRealtime() }
    voice = mine
  }

  /** @return bytes and seconds, or null when there is nothing worth keeping */
  @Synchronized fun stopVoice(): Pair<Long, Double>? {
    val v = voice ?: return null
    voice = null
    val ms = (if (v.endedMs > 0) v.endedMs else SystemClock.elapsedRealtime()) - v.began
    val good = try {
      v.recorder.stop()
      true
    } catch (e: RuntimeException) { // nothing was recorded yet; after the longest time it has stopped by itself
      v.endedMs > 0
    } finally {
      v.recorder.release()
    }
    if (good && ms >= SHORTEST_MS && v.part.length() > 0 && v.part.renameTo(v.file)) return v.file.length() to ms / 1000.0
    v.part.delete()
    return null
  }

  /** @return seconds until the end */
  @Synchronized fun play(context: Context, name: String): Double {
    silence()
    val p = MediaPlayer()
    try {
      p.setDataSource(file(context, name).path)
      p.prepare()
      p.start()
    } catch (e: Exception) {
      p.release()
      throw e
    }
    player = p
    return p.duration / 1000.0
  }

  @Synchronized fun silence() {
    player?.release()
    player = null
  }
}
