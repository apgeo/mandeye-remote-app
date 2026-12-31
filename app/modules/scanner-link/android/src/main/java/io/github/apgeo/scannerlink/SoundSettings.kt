package io.github.apgeo.scannerlink

import org.json.JSONArray
import org.json.JSONException
import org.json.JSONObject

/** Something to play. A message is one of these, or two, one after the other. */
sealed class Part {
  data class BuiltIn(val name: String) : Part()

  /** The spoken sentence of a message */
  data class Words(val code: String) : Part()

  /** A recording of the user, or a copy of a sound of the phone. [instead]: the built-in sound for when it is gone */
  data class Own(val file: String, val instead: String, val mostMs: Long) : Part()
}

/** The groups and messages in assets/sounds/messages.json. */
class SoundCatalogue(text: String) {
  class Group(val id: String, val name: String, val sound: String)
  class Message(val code: String, val group: String, val critical: Boolean, val say: String)

  val groups: Map<String, Group>
  val messages: Map<String, Message>

  init {
    val all = JSONObject(text)
    fun <T> read(what: String, one: (String, JSONObject) -> T) = all.getJSONObject(what).let { o -> o.keys().asSequence().associateWith { one(it, o.getJSONObject(it)) } }
    groups = read("groups") { id, o -> Group(id, o.getString("name"), o.getString("sound")) }
    messages = read("messages") { code, o -> Message(code, o.getString("group"), o.optBoolean("critical"), o.getString("say")) }
  }

  /** A scanner may be newer than the app, and send codes that are not known here. */
  fun groupOf(code: String, critical: Boolean) = messages[code]?.group ?: if (critical) "recording" else "power"
}

/**
 * What the user wants to hear. Stored is only what differs from the defaults, as readable JSON:
 * {"voice": false, "groups": {"lidar": {"how": "sound", "sound": "horn"}}, "messages": {"lidar_dirty": {"how": "silent"}}}
 * Whatever does not fit is left out, one by one, because warnings must never depend on it.
 */
class SoundSettings(private val catalogue: SoundCatalogue, stored: String?) {
  private val changes = clean(stored)

  val text: String get() = changes.toString(2)

  /** Switches off all speaking */
  val voice get() = changes.optBoolean("voice", true)

  /** Critical warnings during a recording: with the alarm volume, and again and again for a while */
  val onSilent get() = changes.optBoolean("on_silent", true)

  private fun of(what: String, name: String) = changes.optJSONObject(what)?.optJSONObject(name)
  private fun JSONObject?.text(name: String) = this?.optString(name, "")?.ifEmpty { null }

  fun vibrates(code: String, critical: Boolean) = of("groups", catalogue.groupOf(code, critical))?.optBoolean("vibrate", true) ?: true

  /** Empty: nothing is to be heard. */
  fun parts(code: String, critical: Boolean) = parts(catalogue.groupOf(code, critical), code, of("messages", code))

  /** What a group or a message sounds like, and whether it is critical. A group is tried with its first message. */
  fun sample(place: String): Pair<List<Part>, Boolean> {
    val message = catalogue.messages[place] ?: catalogue.messages.values.first { it.group == place }
    return parts(message.group, message.code, if (message.code == place) of("messages", place) else null) to message.critical
  }

  private fun parts(id: String, code: String, message: JSONObject?): List<Part> {
    val group = of("groups", id)
    val how = message.text("how") ?: group.text("how") ?: SPOKEN
    if (how == SILENT) return emptyList()
    val words = if (how == SPOKEN && voice && code in catalogue.messages) Part.Words(code) else null
    val standard = catalogue.groups.getValue(id).sound
    val mine = message.text("sound")
    val place = if (mine != null) code else id
    val part = when (val sound = mine ?: group.text("sound") ?: standard) {
      OWN -> Part.Own(fileName(place, OWN), standard, OWN_MOST_MS)
      // They can be long, and what is wrong must not come after half a melody.
      PHONE -> Part.Own(fileName(place, PHONE), standard, if (words != null) PHONE_SHORT_MS else OWN_MOST_MS)
      else -> Part.BuiltIn(sound)
    }
    return listOfNotNull(part, words)
  }

  /** For the screen: everything that is set, and what there is to choose. */
  fun all(): JSONObject {
    fun JSONObject.how(o: JSONObject?) = put("how", o.text("how") ?: JSONObject.NULL).put("sound", o.text("sound") ?: JSONObject.NULL).put("title", o.text("title") ?: JSONObject.NULL)
    val groups = JSONArray()
    for (g in catalogue.groups.values) of("groups", g.id).let {
      groups.put(JSONObject().put("id", g.id).put("name", g.name).how(it).put("how", it.text("how") ?: SPOKEN).put("sound", it.text("sound") ?: g.sound).put("vibrate", it?.optBoolean("vibrate", true) ?: true))
    }
    val messages = JSONArray()
    for (m in catalogue.messages.values) messages.put(JSONObject().put("code", m.code).put("group", m.group).put("say", m.say).how(of("messages", m.code)))
    return JSONObject().put("voice", voice).put("on_silent", onSilent).put("built_in", JSONArray(BUILT_IN)).put("groups", groups).put("messages", messages)
  }

  private fun clean(stored: String?): JSONObject {
    val from = try {
      JSONObject(stored ?: "{}")
    } catch (_: JSONException) {
      JSONObject()
    }
    val out = JSONObject()
    for (name in listOf("voice", "on_silent")) (from.opt(name) as? Boolean)?.let { out.put(name, it) }
    for ((what, names) in listOf("groups" to catalogue.groups.keys, "messages" to catalogue.messages.keys)) {
      val kept = JSONObject()
      for (name in names) {
        val o = from.optJSONObject(what)?.optJSONObject(name) ?: continue
        val good = JSONObject()
        (o.opt("how") as? String)?.takeIf { it in HOW }?.let { good.put("how", it) }
        (o.opt("sound") as? String)?.takeIf { it in BUILT_IN || it == OWN || it == PHONE }?.let { good.put("sound", it) }
        (o.opt("title") as? String)?.let { good.put("title", it) }
        if (what == "groups") (o.opt("vibrate") as? Boolean)?.let { good.put("vibrate", it) }
        if (good.length() > 0) kept.put(name, good)
      }
      if (kept.length() > 0) out.put(what, kept)
    }
    return out
  }

  companion object {
    const val SILENT = "silent"
    const val SPOKEN = "spoken" // the sound, then the words
    const val OWN = "own"
    const val PHONE = "phone"
    const val OWN_MOST_MS = 10_000L
    const val PHONE_SHORT_MS = 3_000L
    val HOW = listOf(SPOKEN, "sound", SILENT)
    val BUILT_IN = listOf("siren", "two_tones", "horn", "falling", "rising", "beeps", "trill", "ping")

    /** @param place the group or message that it belongs to */
    fun fileName(place: String, kind: String): String {
      require(Regex("[a-z_]{1,40}").matches(place) && (kind == OWN || kind == PHONE)) { "Not a sound" }
      return "$kind-$place"
    }
  }
}
