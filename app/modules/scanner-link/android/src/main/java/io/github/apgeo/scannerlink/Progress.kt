package io.github.apgeo.scannerlink

import org.json.JSONException
import org.json.JSONObject
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale

// Around the calculation: which moment and which recording a piece of data belongs to, whether the calculation goes on,
// and what its settings mean while it runs. No Android parts and no clocks here; all times are ms of the phone's uptime.

/** The time of the phone for the lidar's. The delay is not known, but the quickest chunk so far had next to none. */
class LidarClock {
  private var offset = Long.MAX_VALUE

  @Synchronized fun arrived(lidarMs: Long, now: Long) {
    offset = minOf(offset, now - lidarMs)
  }

  /** The lidar's time for one of the phone; null: not known yet. */
  @Synchronized fun lidar(ms: Long): Long? = if (offset == Long.MAX_VALUE) null else ms - offset

  @Synchronized fun at(lidarMs: Long, now: Long) = if (offset == Long.MAX_VALUE) now else minOf(now, lidarMs + offset)
}

/** The last recordings and when they ran, because data can arrive minutes after it was measured. */
class Recordings {
  private class Span(val survey: String, var from: Long, var until: Long?)
  private val spans = ArrayList<Span>()

  /** @param survey null: none runs */
  @Synchronized fun status(survey: String?, elapsedS: Double, now: Long) {
    val from = now - (elapsedS * 1000).toLong()
    val last = spans.lastOrNull()
    if (last != null && last.survey == survey) {
      last.until = null
      last.from = minOf(last.from, from) // a status can be late, never early
      return
    }
    // An end that nobody saw was before the next beginning.
    if (last != null) last.until = minOf(last.until ?: now, if (survey == null) now else from)
    if (survey == null) return
    spans += Span(survey, from, null)
    if (spans.size > MOST) spans.removeAt(0)
  }

  /** The recording at that time and the seconds since its start. */
  @Synchronized fun at(t: Long): Pair<String, Double>? =
    spans.lastOrNull { s -> t >= s.from && s.until.let { it == null || t < it } }?.let { it.survey to (t - it.from) / 1000.0 }

  @Synchronized fun clear() = spans.clear()

  private companion object {
    const val MOST = 10
  }
}

/** Notices that nothing is calculated although it should be. */
class Stopped {
  private var calculated = false
  private var gaveUp = false
  private var since: Long? = null
  private var goodSince: Long? = null
  private var said = 0L
  private var open = false

  @Synchronized fun calculated() {
    calculated = true
    gaveUp = false
  }

  /** It will not begin again by itself, so there is nothing to wait for. */
  @Synchronized fun gaveUp() {
    gaveUp = true
  }

  /** How long nothing was calculated. */
  @Synchronized fun seconds(now: Long) = since?.let { (now - it) / 1000.0 } ?: 0.0

  /**
   * To be asked about once a second.
   * @param check settings: min_s, clear_s, repeat_s  @return begin, repeat, end, or null: nothing to tell
   */
  @Synchronized fun look(now: Long, should: Boolean, check: JSONObject): String? {
    val good = calculated
    calculated = false
    fun ms(name: String) = (check.getDouble(name) * 1000).toLong()
    if (!should || good) {
      since = null
      if (!should) gaveUp = false
      val from = goodSince ?: now.also { goodSince = it }
      if (!open || should && now - from < ms("clear_s")) return null
      open = false
      return "end"
    }
    goodSince = null
    val from = since ?: now.also { since = it }
    val phase = if (!open && (gaveUp || now - from >= ms("min_s"))) "begin" else if (open && now - said >= ms("repeat_s")) "repeat" else return null
    open = true
    said = now
    return phase
  }

  companion object {
    /** @param state of [Odometry] */
    fun text(state: String) = when (state) {
      "failed" -> "The phone has stopped calculating the way. The recording is not affected."
      "silent" -> "The way is not calculated: the lidar's data does not arrive."
      "unavailable" -> "The way is not calculated: this scanner does not offer the data for it."
      else -> "The way is not calculated: no data from the scanner."
    }
  }
}

/** How long to wait before the calculation begins again after a failure. */
class Attempts {
  private var failed = 0
  private var last = 0L

  /** @return ms, or null: it has failed too often */
  fun pause(now: Long): Long? {
    if (now - last > CALM_MS) failed = 0
    last = now
    return if (++failed > MOST) null else 1000L shl failed
  }

  private companion object {
    const val MOST = 5
    const val CALM_MS = 600_000
  }
}

/** The settings of the calculation, as `odometry/src/settings.cpp` knows them, while a map grows. */
object Values {
  private val WAYS = listOf("show", "sound", "vibrate", "notify")

  /** The part that a running calculation cannot take over: when it changes, a new map has to begin. */
  fun calculation(settings: JSONObject): String {
    val o = JSONObject(settings.toString())
    for (name in listOf("trial", "stream", "maps")) o.remove(name) // read when they are needed
    o.optJSONObject("rest")?.let { rest -> for (name in listOf("enough_s", "again_s", "hints")) rest.remove(name) } // for the app
    o.optJSONObject("loops")?.remove("automatic")
    val checks = o.getJSONObject("checks")
    checks.remove("stopped") // see [Stopped]
    for (kind in checks.keys()) for (name in WAYS + "on") checks.getJSONObject(kind).remove(name)
    return o.toString()
  }

  /** For the calculation: every check runs, and [told] leaves out what is off, so that it can be switched on at any time. */
  fun everyCheck(changes: String, settings: JSONObject): String {
    val o = JSONObject(changes)
    val checks = o.optJSONObject("checks") ?: JSONObject().also { o.put("checks", it) }
    for (kind in settings.getJSONObject("checks").keys()) (checks.optJSONObject(kind) ?: JSONObject().also { checks.put(kind, it) }).put("on", true)
    return o.toString()
  }

  /** Whether to tell this event, after giving it the ways of telling that are set now. */
  fun told(event: JSONObject, settings: JSONObject): Boolean {
    val check = settings.getJSONObject("checks").getJSONObject(event.getString("kind"))
    for (way in WAYS) event.put(way, check.getBoolean(way))
    return check.getBoolean("on")
  }

  /**
   * What still fits of changes that were stored by another version of the app.
   * @param check throws IllegalArgumentException for values that do not fit  @return the rest, and the names of what was left out
   */
  fun fitting(changes: String, check: (String) -> Unit): Pair<String, List<String>> {
    val out = JSONObject()
    val dropped = ArrayList<String>()
    fun walk(o: JSONObject, path: List<String>) {
      for (name in o.keys()) {
        val here = path + name
        val value = o.get(name)
        if (value is JSONObject) {
          walk(value, here)
          continue
        }
        val more = JSONObject(out.toString())
        var at = more
        for (group in path) at = at.optJSONObject(group) ?: JSONObject().also { new -> at.put(group, new) }
        at.put(name, value)
        try {
          check(more.toString())
          var kept = out
          for (group in path) kept = kept.optJSONObject(group) ?: JSONObject().also { new -> kept.put(group, new) }
          kept.put(name, value)
        } catch (_: IllegalArgumentException) {
          dropped += here.joinToString(".")
        }
      }
    }
    try {
      walk(JSONObject(changes), emptyList())
    } catch (_: JSONException) {
      return "{}" to listOf("all")
    }
    return out.toString() to dropped
  }
}

/** What a notification says once its problem is over, for whoever takes out the phone only then. */
fun afterwards(kind: String, text: String, began: Long, goesOn: Boolean): String {
  val at = SimpleDateFormat("HH:mm", Locale.US).format(Date(began))
  return when (kind) {
    "lost" -> "Tracking was lost at $at" + if (goesOn) ", following again." else "."
    "tilt" -> "The map was tilted at $at" + if (goesOn) ", now it is level again. What was mapped meanwhile may be wrong." else "."
    "stopped" -> "The phone stopped calculating the way at $at" + if (goesOn) ", it goes on again." else "."
    else -> "At $at: $text" + if (goesOn) " It is over." else ""
  }
}
