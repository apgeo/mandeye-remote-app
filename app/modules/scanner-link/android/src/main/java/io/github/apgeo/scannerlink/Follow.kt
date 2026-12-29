package io.github.apgeo.scannerlink

import org.json.JSONArray
import org.json.JSONObject
import java.io.IOException

/**
 * How far the calculation has followed each recording, for the summary afterwards. The calculation may begin before a
 * recording, during it, and anew in the middle of it. Has no Android parts.
 */
class Follow(text: String?) {
  private val done = ArrayList<JSONObject>()
  private var now: JSONObject? = null
  private var walked = -1.0
  private var breaks = 0
  /** Whether [text] says more than when it was last asked. */
  @Volatile var changed = false
    private set

  init {
    try {
      val a = JSONArray(text ?: "[]")
      for (i in 0 until a.length()) done += a.getJSONObject(i)
    } catch (_: org.json.JSONException) {
      done.clear()
    }
  }

  /** @param survey the one that runs now, null: none  @return whether something ended that is worth storing */
  @Synchronized fun recording(survey: String?): Boolean {
    if (now?.getString("survey") == survey) return false
    val ended = now != null
    now = null
    if (survey == null) return ended
    now = done.find { it.getString("survey") == survey } ?: JSONObject().put("survey", survey).put("walkedM", 0.0).put("losses", 0)
      .put("sinceS", JSONObject.NULL).put("untilS", JSONObject.NULL).put("anew", 0).also {
        done += it
        changed = true
        while (done.size > MOST) done.removeAt(0)
      }
    return ended
  }

  /** The calculation begins from nothing: its numbers start at 0 again. */
  @Synchronized fun anew() {
    walked = -1.0
    breaks = 0
  }

  /**
   * @param at the recording that ran when this was measured, and the seconds since its start; null: none ran. After a WiFi gap that need
   * not be the one that runs now.
   * @param walkedM and lost since the calculation began
   */
  @Synchronized fun step(at: Pair<String, Double>?, following: Boolean, walkedM: Double, lost: Int) {
    val r = at?.let { (survey, _) -> done.find { it.getString("survey") == survey } }
    if (r != null) {
      val elapsedS = at.second
      changed = true
      if (following) {
        if (r.isNull("sinceS")) r.put("sinceS", elapsedS)
        else if (walked < 0) r.put("anew", r.getInt("anew") + 1)
        r.put("untilS", elapsedS)
      }
      if (walked >= 0 && !r.isNull("sinceS")) {
        r.put("walkedM", r.getDouble("walkedM") + maxOf(0.0, walkedM - walked))
        r.put("losses", r.getInt("losses") + maxOf(0, lost - breaks))
      }
    }
    if (following || walked >= 0) {
      walked = walkedM
      breaks = lost
    }
  }

  @Synchronized fun of(survey: String): String? = done.find { it.getString("survey") == survey }?.toString()
  @Synchronized fun text(): String = JSONArray(done).toString().also { changed = false }

  companion object {
    private const val MOST = 50

    /** @param numbers of the calculation; an older one does not say whether the last chunk found its place in the map */
    fun following(numbers: JSONObject) = if (numbers.isNull("placed")) numbers.getInt("map_cells") > 0 else numbers.optInt("placed") > 0
  }
}

/**
 * The last events, as they are kept in a file: one JSON per line. Has no Android parts.
 * @param failed is told why the file could not be used. The events are then kept in memory only: a full phone must not end the app.
 */
class EventLog(private val file: java.io.File, private val failed: (IOException) -> Unit = {}) {
  private val lines = ArrayList<String>()
  private var whole = true // the file ends with a whole line, so that something can be added to it

  init {
    try {
      if (file.exists()) {
        val text = file.readText()
        whole = text.isEmpty() || text.endsWith("\n")
        lines += text.lines().filter { it.startsWith("{") && it.endsWith("}") }.takeLast(MOST)
      }
    } catch (e: IOException) {
      whole = false
      failed(e)
    }
  }

  @Synchronized fun add(event: String) {
    lines += event
    try {
      if (lines.size > MOST + MOST / 4 || !whole) {
        val kept = lines.takeLast(MOST)
        lines.clear()
        lines += kept
        val new = java.io.File(file.path + ".new") // first beside it, so that a full phone does not cost the old ones
        new.writeText(kept.joinToString("") { "$it\n" })
        if (!new.renameTo(file)) throw IOException("Cannot replace ${file.name}")
        whole = true
      } else file.appendText("$event\n")
    } catch (e: IOException) {
      whole = false
      failed(e)
    }
  }

  @Synchronized fun all(): String = lines.joinToString(",", "[", "]")

  companion object {
    const val MOST = 2000
  }
}
