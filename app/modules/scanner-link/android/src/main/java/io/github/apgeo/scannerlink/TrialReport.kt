package io.github.apgeo.scannerlink

import org.json.JSONArray
import org.json.JSONObject
import java.util.Locale

/** The text of the speed trial, for reading and sharing. Has no Android parts. */
object TrialReport {
  private val HEAT = listOf("none", "light", "moderate", "severe", "critical", "emergency", "shutdown")
  fun heat(status: Int) = if (status < 0) "not known" else HEAT.getOrElse(status) { "$status" }

  /**
   * @param o phone, android, cores, app; prepareS; races: results of Trial::race; chamber: result of Trial::chamber; paced: preset; slices: results of
   * Trial::pace, each with heat (-1: not known), battery (%), batteryC, memoryMb, screen, saver, charging (true or false); total: result of Trial::total; ended: how it ended, or nothing while it runs
   */
  fun text(o: JSONObject): String {
    val out = StringBuilder()
    fun line(s: String = "") { out.append(s).append('\n') }
    line("MANDEYE speed trial")
    line("Phone: ${o.optString("phone")}, Android ${o.optString("android")}, ${o.optInt("cores")} cores, app ${o.optString("app")}")
    line("The way of an invented cave, calculated on this phone. No scanner and no real data.")
    if (o.has("prepareS")) line("Making the cave took ${n(o.getDouble("prepareS"), 0)} s")
    line()
    line("Without pauses")
    val races = o.optJSONArray("races") ?: JSONArray()
    for (i in 0 until races.length()) result(races.getJSONObject(i)).forEach(::line)
    o.optJSONObject("chamber")?.let {
      line()
      line("Large chamber without pauses: the hard case, ${it.optInt("points")} points per chunk are left after thinning")
      result(it).forEach(::line)
    }
    val slices = o.optJSONArray("slices") ?: JSONArray()
    if (slices.length() > 0) {
      line()
      line("At the pace of a recording, preset ${o.optString("paced")}")
      o.optJSONObject("total")?.let { t ->
        result(t.put("preset", "all ${n(t.optDouble("seconds", 0.0) / 60, 1)} minutes")).forEach(::line)
        line("  behind: ${t.optInt("behind_events")} times, at most ${n(t.optDouble("behind_most_s", 0.0), 1)} s")
        val changes = t.optJSONArray("changes") ?: JSONArray()
        for (i in 0 until changes.length()) changes.getJSONObject(i).let { line("  preset ${it.getString("to")} from minute ${n(it.getDouble("s") / 60, 1)}") }
      }
      var hottest = -1
      var warmest = Double.NaN
      var memory = 0.0
      var charging = o.optBoolean("charging")
      for (i in 0 until slices.length()) slices.getJSONObject(i).let {
        hottest = maxOf(hottest, it.optInt("heat", -1))
        val c = it.optDouble("batteryC")
        if (!c.isNaN() && !(c <= warmest)) warmest = c
        memory = maxOf(memory, it.optDouble("memoryMb", 0.0))
        charging = charging || it.optBoolean("charging")
      }
      val first = slices.getJSONObject(0)
      val last = slices.getJSONObject(slices.length() - 1)
      line("  heat, as Android sees it: at most ${heat(hottest)}")
      line("  battery: ${first.optInt("battery")} % to ${last.optInt("battery")} %, at most ${n(warmest, 1)} °C${if (charging) ", charging" else ""}")
      line("  memory of the app: at most ${n(memory, 0)} MB")
      line()
      line("minute  median  95 %  worst ms  behind s  heat  battery  °C  MB  screen  saver  charging  preset")
      // one line a minute is enough to read
      var minute = -1
      for (i in 0 until slices.length()) {
        val s = slices.getJSONObject(i)
        val at = (s.optDouble("at_s", 0.0) / 60).toInt()
        if (at == minute && i != slices.length() - 1) continue
        minute = at
        line(listOf(n(s.optDouble("at_s", 0.0) / 60, 1), ms(s, "ms", "median", 0), ms(s, "ms", "p95", 0), ms(s, "ms", "worst", 0),
          n(s.optDouble("behind_s"), 1), heat(s.optInt("heat", -1)), "${s.optInt("battery")} %", n(s.optDouble("batteryC"), 1), n(s.optDouble("memoryMb"), 0),
          yes(s, "screen", "on", "off"), yes(s, "saver", "on", "off"), yes(s, "charging", "yes", "no"), s.optString("preset")).joinToString("  "))
      }
    }
    line()
    line(o.optString("ended").ifEmpty { "Not finished yet" })
    return out.toString()
  }

  private fun result(r: JSONObject): List<String> {
    val faster = if (r.isNull("ms")) Double.NaN else r.optDouble("faster")
    val error = r.optJSONObject("error_m")
    return listOf("  ${r.optString("preset")}: ${n(faster, 1)} times faster than real time",
      "    per chunk of 0.1 s: ${spread(r, "ms")}",
      "    processor time: ${spread(r, "cpu_ms")}",
      "    off the true way: " + (error?.let { "${n(it.optDouble("mean") * 100, 1)} cm on average, at most ${n(it.optDouble("most") * 100, 1)} cm" } ?: "not measured") +
        (if (r.optInt("lost") > 0) ", lost ${r.optInt("lost")} times" else ""))
  }

  /** The group is null when no chunk found its place in the map. */
  private fun ms(r: JSONObject, group: String, name: String, digits: Int) = n(r.optJSONObject(group)?.optDouble(name) ?: Double.NaN, digits)
  private fun spread(r: JSONObject, group: String) = "median ${ms(r, group, "median", 1)}, 95 % ${ms(r, group, "p95", 1)}, worst ${ms(r, group, "worst", 1)} ms"
  private fun yes(o: JSONObject, name: String, yes: String, no: String) = if (o.isNull(name)) "–" else if (o.optBoolean(name)) yes else no

  private fun n(v: Double, digits: Int) = if (v.isNaN()) "–" else String.format(Locale.US, "%.${digits}f", v)
}
