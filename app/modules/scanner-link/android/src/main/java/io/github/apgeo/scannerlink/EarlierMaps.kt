package io.github.apgeo.scannerlink

import org.json.JSONArray
import org.json.JSONException
import org.json.JSONObject
import java.io.ByteArrayOutputStream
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
    val new = File(target.path + ".new") // a phone can run out of power while writing
    DataOutputStream(new.outputStream().buffered()).use { out ->
      out.writeUTF(about.toString())
      out.write(ByteArrayOutputStream().also { b -> GZIPOutputStream(b).use { it.write(map) } }.toByteArray())
    }
    if (!new.renameTo(target)) throw IOException("The map cannot be kept")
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
}
