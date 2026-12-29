package io.github.apgeo.scannerlink

import org.json.JSONArray
import org.json.JSONObject

/**
 * How far the calculation has followed each recording, for the summary afterwards. The calculation may begin before a
 * recording, during it, and anew in the middle of it. Has no Android parts.
 */
class Follow(text: String?) {
  private val done = ArrayList<JSONObject>()
  private var now: JSONObject? = null
  private var walked = -1.0
  private var breaks = 0

  init {
    try {
      val a = JSONArray(text ?: "[]")
      for (i in 0 until a.length()) done += a.getJSONObject(i)
    } catch (_: org.json.JSONException) {
      done.clear()
    }
  }

  /** @param survey null: no recording runs  @return whether something ended that is worth storing */
  @Synchronized fun recording(survey: String?): Boolean {
    if (now?.getString("survey") == survey) return false
    val ended = now != null
    now = null
    if (survey == null) return ended
    now = done.find { it.getString("survey") == survey } ?: JSONObject().put("survey", survey).put("walkedM", 0.0).put("losses", 0)
      .put("sinceS", JSONObject.NULL).put("untilS", JSONObject.NULL).put("anew", 0).also {
        done += it
        while (done.size > MOST) done.removeAt(0)
      }
    return ended
  }

  /** The calculation begins from nothing: its numbers start at 0 again. */
  @Synchronized fun anew() {
    walked = -1.0
    breaks = 0
  }

  /** @param elapsedS of the recording, null: not known  @param walkedM and lost since the calculation began */
  @Synchronized fun step(elapsedS: Double?, following: Boolean, walkedM: Double, lost: Int) {
    val r = now
    if (r != null && elapsedS != null) {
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
  @Synchronized fun text(): String = JSONArray(done).toString()

  private companion object {
    const val MOST = 50
  }
}

/** The last events, as they are kept in a file: one JSON per line. Has no Android parts. */
class EventLog(private val file: java.io.File) {
  private val lines = ArrayList<String>()

  init {
    if (file.exists()) lines += file.readLines().filter { it.startsWith("{") && it.endsWith("}") }.takeLast(MOST)
  }

  @Synchronized fun add(event: String) {
    lines += event
    if (lines.size > MOST + MOST / 4) {
      val kept = lines.takeLast(MOST)
      lines.clear()
      lines += kept
      file.writeText(kept.joinToString("") { "$it\n" })
    } else file.appendText("$event\n")
  }

  @Synchronized fun all(): String = lines.joinToString(",", "[", "]")

  companion object {
    const val MOST = 2000
  }
}
