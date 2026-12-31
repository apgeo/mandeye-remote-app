package io.github.apgeo.scannerlink

import org.json.JSONException
import org.json.JSONObject

/** One time that a message is played. loud: with the volume of alarms if there is any, so also when the phone is on silent */
class Run(val key: String, val parts: List<Part>, val loud: Boolean, val mostMs: Long)

/** Which volume of the phone something uses. */
enum class Volume {
  ALARM, NOTIFICATION;

  companion object {
    /** @param notifications their volume, 0 if the phone is on silent  @return null: it cannot be heard */
    fun of(loud: Boolean, alarms: Int, notifications: Int) = if (loud && alarms > 0) ALARM else if (notifications > 0) NOTIFICATION else null
  }
}

/** stop: end what is playing. run: what begins now. againMs: when to look again at the latest; null: nothing waits */
class Step(val stop: Boolean, val run: Run?, val againMs: Long?)

/**
 * Decides what sounds when. Has no Android parts and no clock of its own, so it can be checked on a PC; [now] is always the
 * time since the phone was switched on, in ms.
 *
 * Only one thing sounds at a time: first what is critical and was not heard yet, then the others in their order, then
 * what is repeated. A critical warning of a recording is repeated until somebody reacts, it is over, or [LIMIT_MS] have
 * passed since it was first heard, pauses included. Everything else sounds once.
 *
 * @param parts what a message sounds like, by code and whether it is critical
 * @param onSilent whether critical warnings of a recording may be loud and repeated
 * @param length of these parts, in ms
 */
class SoundPolicy(private val parts: (String, Boolean) -> List<Part>, private val onSilent: () -> Boolean, private val length: (List<Part>) -> Long) {
  private inner class Warning(val key: String, val code: String, val critical: Boolean, var risk: Boolean, val at: Long, var due: Long) {
    var used = 0L // of the limit, before [since]
    var since: Long? = null // it has been sounding since, pauses included
    var spent = 0L // what will be used when the present run ends
    var last: Long? = null // end of the last run
    var heard = false
    var once = false // it came back soon, and has had its time
    var done = false // it goes on, but there is nothing more to hear
    var seen = false // the user has reacted
    var over = false

    val loud get() = critical && risk && onSilent()
    fun usedAt(now: Long) = used + (since?.let { now - it } ?: 0)
    fun sounds() = parts(code, critical)
  }

  private class Before(val at: Long, val used: Long, val last: Long?, val critical: Boolean = false, val risk: Boolean = false, val done: Boolean = false, val seen: Boolean = false)

  private val warnings = LinkedHashMap<String, Warning>()
  private val ended = HashMap<String, Before>()
  private var restored: Map<String, Before> = emptyMap()
  private var playing: Warning? = null
  private var cut = false // what plays is to end now
  private var risk = false

  /** Whether something is being repeated, or will be: then it makes sense to offer "Quiet". */
  val isInsisting get() = warnings.values.any { it.loud && !it.done && it.sounds().isNotEmpty() }

  /** Whether a recording runs, or has just broken off. What was critical already counts from now on. */
  fun recording(on: Boolean, now: Long) {
    if (on && !risk) for (w in warnings.values) if (w.critical && !w.risk && !w.seen) {
      w.risk = true
      w.done = false
      w.heard = false
      w.once = false
      w.used = 0
      w.since = null
      w.due = now
    }
    risk = on
  }

  /** @param atRisk it concerns a recording  @param began when the problem began, if that is known */
  fun announce(key: String, code: String, critical: Boolean, atRisk: Boolean, now: Long, began: Long = now) {
    val old = warnings[key]
    if (old != null && old.critical == critical && (critical || old === playing || !old.heard && !old.done)) return // known, or it is just being said, or will be
    playing?.let {
      if (it.key == key && it.over && it.critical == critical) { // back before it was said to the end
        it.over = false
        ended.remove(key)
        warnings[key] = it
        return
      }
    }
    val w = Warning(key, code, critical, critical && atRisk, now, now)
    val gone = ended.remove(key)
    val before = restored[key]
    val needs = length(w.sounds())
    if (before != null && began <= before.at + SAME_MS && before.critical == critical && (before.risk || !w.risk)) { // Android had ended the app meanwhile
      w.used = before.used
      w.seen = before.seen
      w.done = before.seen || before.done || w.loud && LIMIT_MS - w.used < needs
    } else if (gone?.last != null && now - gone.at < AGAIN_MS) { // a loose plug must not sound without end
      w.used = gone.used
      w.last = gone.last
      if (!w.loud || LIMIT_MS - gone.used < needs) {
        w.once = true
        w.due = maxOf(now, gone.last + if (w.loud) LIMIT_MS else BETWEEN_MS)
      }
    }
    warnings.remove(key) // so that it comes last
    warnings[key] = w
  }

  /** The problem is over. What is just being said is said to its end. */
  fun end(key: String, now: Long) {
    val w = warnings.remove(key) ?: return
    w.over = true
    ended.entries.removeAll { now - it.value.at > AGAIN_MS }
    ended[key] = Before(now, w.usedAt(now), w.last ?: if (w === playing) now else null)
  }

  /** The user has touched the app. That is no reaction to what began in the same moment or was not heard yet, and what sounds only once is said to its end. */
  fun touched(now: Long) {
    for (w in warnings.values.filter { it.loud && !it.done && it.usedAt(now) >= MOMENT_MS }) quiet(w.key)
  }

  /** The user has reacted: to one, or to all. */
  fun quiet(key: String? = null) {
    for (w in warnings.values) if (key == null || w.key == key) {
      w.done = true
      w.seen = true
    }
    if (key == null || playing?.key == key) cut = playing != null
  }

  /** Nothing is known any more, for example because another scanner was chosen. */
  fun clear() {
    warnings.clear()
    ended.clear()
    restored = emptyMap()
    risk = false
    cut = playing != null
  }

  /** What plays has come to its end by itself. */
  fun finished(now: Long) {
    val w = playing ?: return
    playing = null
    cut = false
    w.heard = true
    w.last = now
    if (w.loud && !w.once) w.due = now + PAUSE_MS else w.done = true
  }

  /** @param blocked nothing may sound now: a phone call, or a voice note is being recorded */
  fun look(now: Long, blocked: Boolean): Step {
    val p = playing
    var stop = cut
    val urgent = warnings.values.firstOrNull { it.critical && !it.heard && !it.done && it.due <= now && it !== p && it.sounds().isNotEmpty() }
    if (p != null && !cut && (blocked || urgent != null && !p.critical)) stop = true // it is still to be heard, if it does not get too late
    if (stop) {
      playing = null
      cut = false
    }
    for (w in warnings.values) {
      if (blocked && w.since != null) {
        w.used = w.usedAt(now)
        w.since = null
      }
      if (!w.done && !w.critical && w !== playing && now - w.due > LATE_MS) w.done = true
      if (!w.done && w !== playing && if (w.loud && !w.once) LIMIT_MS - w.usedAt(now) < (if (w.heard) length(w.sounds()) else 1) else w.heard) w.done = true
    }
    if (playing != null) return Step(stop, null, WATCH_MS)
    val waiting = warnings.values.filter { !it.done && it.sounds().isNotEmpty() }
    if (blocked) return Step(stop, null, if (waiting.isEmpty()) null else BLOCKED_MS)
    val due = waiting.filter { it.due <= now }
    val next = urgent?.takeIf { it in due } ?: due.firstOrNull { !it.heard } ?: due.minByOrNull { it.due }
      ?: return Step(stop, null, waiting.minOfOrNull { it.due - now })
    playing = next
    val sounds = next.sounds()
    val repeats = next.loud && !next.once
    val most = if (repeats) (LIMIT_MS - next.usedAt(now)).coerceAtLeast(0) else LIMIT_MS
    if (repeats && next.since == null) next.since = now
    next.spent = next.usedAt(now) + minOf(most, length(sounds))
    return Step(stop, Run(next.key, sounds, next.loud, most), WATCH_MS)
  }

  /** For [restore], after Android has ended the app and started it again. @param boot how often the phone was switched on: its time begins anew then */
  fun state(boot: Int): String = JSONObject().put("boot", boot).put("warnings", JSONObject().also { all ->
    for (w in warnings.values) all.put(w.key, JSONObject().put("at", w.at).put("used", w.spent).put("critical", w.critical).put("risk", w.risk).put("done", w.done).put("seen", w.seen))
  }).toString()

  fun restore(state: String?, boot: Int) {
    restored = try {
      val stored = JSONObject(state ?: "{}")
      val all = if (stored.getInt("boot") == boot) stored.getJSONObject("warnings") else JSONObject()
      all.keys().asSequence().associateWith { all.getJSONObject(it).run { Before(getLong("at"), getLong("used"), null, getBoolean("critical"), getBoolean("risk"), getBoolean("done"), getBoolean("seen")) } }
    } catch (_: JSONException) {
      emptyMap()
    }
  }

  companion object {
    const val LIMIT_MS = 20_000L
    const val PAUSE_MS = 1_500L
    const val LATE_MS = 20_000L // a message that could not sound for so long is old
    const val AGAIN_MS = 60_000L // what comes back sooner is the same trouble
    const val BETWEEN_MS = 10_000L
    const val SAME_MS = 5_000L
    const val MOMENT_MS = 1_000L
    const val WATCH_MS = 500L // for a call that comes in
    const val BLOCKED_MS = 1_000L
  }
}
