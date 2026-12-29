package io.github.apgeo.scannerlink

import org.json.JSONArray
import org.json.JSONException
import org.json.JSONObject
import java.io.DataInputStream
import java.io.DataOutputStream
import java.io.File
import java.io.IOException
import java.net.URLEncoder
import java.util.zip.GZIPInputStream
import java.util.zip.GZIPOutputStream

/** The finished maps of recordings, one file for each, so that a later one can go on in the same map. Has no Android parts. */
class EarlierMaps(private val folder: File) {
  private fun file(survey: String) = File(folder, URLEncoder.encode(survey, "UTF-8") + ".map")
  private fun files() = folder.listFiles { f -> f.name.endsWith(".map") }?.sortedByDescending { it.lastModified() } ?: emptyList()

  /** @param about survey, name, time, metres  @param keep so many at most, the newest first  @param bytes of all together */
  @Synchronized fun save(about: JSONObject, map: ByteArray, keep: Int, bytes: Long) {
    folder.mkdirs()
    val target = file(about.getString("survey"))
    // A phone can run out of power while writing, so the old one stays until the new one is complete.
    folder.listFiles { f -> f.name.endsWith(NEW) }?.forEach { it.delete() }
    val new = File(folder, target.name + NEW)
    try {
      new.outputStream().use { onDisk ->
        val out = DataOutputStream(onDisk.buffered())
        out.writeUTF(about.toString())
        GZIPOutputStream(out).apply { write(map) }.finish()
        out.flush()
        onDisk.fd.sync() // or the name could be there without the content
      }
      if (!new.renameTo(target)) throw IOException("The map cannot be kept")
    } finally {
      new.delete() // still there only if something went wrong
    }
    var sum = 0L
    files().forEachIndexed { i, f ->
      sum += f.length()
      if (i >= keep || sum > bytes) f.delete()
    }
  }

  /** The newest first: survey, name, time, metres, bytes. */
  @Synchronized fun list(): String {
    val all = JSONArray()
    for (f in files()) try {
      all.put(JSONObject(DataInputStream(f.inputStream().buffered()).use { it.readUTF() }).put("bytes", f.length()))
    } catch (_: IOException) { // damaged: as if it were not there
    } catch (_: JSONException) {
    }
    return all.toString()
  }

  /** @param take throws if it cannot use the map  @return false: there is none, it is damaged or of another version, or too large for this phone */
  fun give(survey: String, take: (ByteArray) -> Unit): Boolean = try {
    read(survey)?.let(take) != null
  } catch (_: RuntimeException) {
    false
  } catch (_: OutOfMemoryError) { // a new map needs much less
    false
  }

  /** null: there is none, or it is damaged */
  @Synchronized fun read(survey: String): ByteArray? = try {
    DataInputStream(file(survey).inputStream().buffered()).use {
      it.readUTF()
      GZIPInputStream(it).readBytes()
    }
  } catch (_: IOException) {
    null
  }

  @Synchronized fun forget(survey: String) = file(survey).delete()

  private companion object { const val NEW = ".new" }
}
