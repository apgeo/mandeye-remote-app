package io.github.apgeo.scannerlink

import org.json.JSONArray
import org.json.JSONObject
import org.junit.Assert.assertArrayEquals
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertThrows
import org.junit.Assert.assertTrue
import org.junit.Test
import java.io.DataInputStream
import java.io.File
import java.io.IOException
import java.nio.ByteBuffer
import java.nio.ByteOrder

class OdometryTest {
  private fun message(kind: String, vararg v: Int): ByteArray =
    ByteBuffer.allocate(8 + 4 * v.size).order(ByteOrder.LITTLE_ENDIAN).put(kind.toByteArray()).putInt(4 * v.size).apply { v.forEach { putInt(it) } }.array()

  /** The head of a chunk, without content. */
  private fun chunk(run: Int, number: Int, lidarMs: Long, jumped: Int = 0): ByteArray =
    ByteBuffer.allocate(56).order(ByteOrder.LITTLE_ENDIAN).put("MLC1".toByteArray()).putInt(48).putInt(run).putInt(number).putLong(lidarMs * 1_000_000)
      .putShort(0).putShort(jumped.toShort()).array()

  @Test fun `messages are read whole and a wrong size is refused`() {
    val both = message("MLC1", 7, 0) + message("MPX1")
    val input = DataInputStream(both.inputStream())
    assertArrayEquals(message("MLC1", 7, 0), Messages.read(input))
    assertEquals("MPX1", Messages.kind(Messages.read(input)))
    val wrong = ByteBuffer.allocate(8).order(ByteOrder.LITTLE_ENDIAN).put("MLC1".toByteArray()).putInt(-5).array()
    try {
      Messages.read(DataInputStream(wrong.inputStream()))
      throw AssertionError("accepted")
    } catch (_: IOException) {
      // as it should be
    }
  }

  @Test fun `after a gap the next chunk is asked for, and nothing is used twice`() {
    val p = ChunkPlace()
    assertEquals("/v1/chunks?thin=0.1&samples=20", p.path(0.1, 20))
    assertTrue(p.accept(chunk(-2, 5, 0)))
    assertEquals("/v1/chunks?thin=0.1&samples=20&run=4294967294&from=6", p.path(0.1, 20))
    assertFalse(p.accept(chunk(-2, 5, 0)))
    assertTrue(p.accept(message("MLG1", -2, 6, 9)))
    assertTrue(p.accept(chunk(-2, 10, 0)))
    assertTrue("the scanner was restarted", p.accept(chunk(3, 0, 0)))
    assertFalse(p.accept(message("XXXX", 3, 1)))
    assertTrue(p.path(0.1, 20).endsWith("&run=3&from=1"))
  }

  @Test fun `a gap before the first chunk is no loss`() {
    assertFalse(ChunkPlace().accept(message("MLG1", 1, 0, 9)))
  }

  @Test fun `a screen opened later gets everything, and a new map begins again`() {
    val kept = Kept()
    val first = kept.clear()
    kept.add(first, byteArrayOf(1))
    kept.add(first, byteArrayOf())
    kept.add(first, byteArrayOf(2))
    val reader = kept.Reader()
    assertArrayEquals(byteArrayOf(1), reader.next(1))
    assertArrayEquals(byteArrayOf(2), reader.next(1))
    assertNull(reader.next(1))
    val second = kept.clear()
    kept.add(first, byteArrayOf(9)) // the old calculation, just ending
    kept.add(second, byteArrayOf(3))
    assertArrayEquals(byteArrayOf(3), reader.next(1))
    assertNull(reader.next(1))
  }

  @Test fun `a recording counts only what was walked during it`() {
    val f = Follow(null)
    f.step(null, true, 50.0, 2) // before the recording
    assertFalse(f.recording("a"))
    f.step("a" to 1.0, true, 51.0, 2)
    f.step("a" to 2.0, true, 53.0, 3)
    var r = JSONObject(f.of("a")!!)
    assertEquals(3.0, r.getDouble("walkedM"), 1e-9)
    assertEquals(1, r.getInt("losses"))
    assertEquals(1.0, r.getDouble("sinceS"), 1e-9)
    f.anew() // new map in the middle
    f.step("a" to 3.0, false, 0.0, 0)
    f.step("a" to 4.0, true, 0.0, 0)
    f.step("a" to 5.0, true, 2.0, 0)
    assertTrue(f.recording(null))
    f.step(null, true, 90.0, 9)
    r = JSONObject(Follow(f.text()).of("a")!!)
    assertEquals(5.0, r.getDouble("walkedM"), 1e-9)
    assertEquals(1, r.getInt("losses"))
    assertEquals(1, r.getInt("anew"))
    assertEquals(5.0, r.getDouble("untilS"), 1e-9)
    assertNull(f.of("b"))
  }

  @Test fun `a recording without the calculation says so`() {
    val f = Follow("damaged")
    f.recording("a")
    f.step("a" to 9.0, false, 0.0, 0)
    assertTrue(JSONObject(f.of("a")!!).isNull("sinceS"))
  }

  @Test fun `data that comes late counts for the recording it was measured in`() {
    val f = Follow(null)
    val r = Recordings()
    r.status(null, 0.0, 1_000)
    assertNull(r.at(1_000))
    r.status("a", 2.0, 12_000)
    f.recording("a")
    r.status("a", 10.0, 23_000) // came 3 s late
    assertEquals("a" to 5.0, r.at(15_000))
    assertNull(r.at(9_000))
    // the link is lost at 25 s; meanwhile "a" ends, and "b" begins at 60 s
    r.status("b", 40.0, 100_000)
    f.recording("b")
    f.step(null, true, 0.0, 0)
    f.step(r.at(30_000), true, 7.0, 1)
    f.step(r.at(70_000), true, 9.0, 1)
    assertEquals(7.0, JSONObject(f.of("a")!!).getDouble("walkedM"), 1e-9)
    assertEquals(20.0, JSONObject(f.of("a")!!).getDouble("untilS"), 1e-9)
    assertEquals(2.0, JSONObject(f.of("b")!!).getDouble("walkedM"), 1e-9)
    assertEquals(0, JSONObject(f.of("b")!!).getInt("losses"))
    r.status(null, 0.0, 110_000)
    assertEquals("b", r.at(109_000)?.first)
    assertNull(r.at(111_000))
  }

  @Test fun `the moment of a chunk comes from the lidar's clock, not from when it arrived`() {
    val a = Arrivals()
    val first = a.arrived(chunk(1, 0, 5_000), 100_200)
    a.arrived(chunk(1, 1, 5_100), 100_250) // the quickest
    val late = a.arrived(chunk(1, 2, 5_200), 160_000) // after a WiFi gap
    assertEquals(100_150L, first.measured(200_000))
    assertEquals(100_350L, late.measured(200_000))
    assertEquals(100_350L, a.arrived(message("MLG1", 1, 3, 9), 160_000).measured(200_000))
    val other = a.arrived(chunk(1, 10, 900_000, jumped = 1), 161_000)
    assertEquals(161_000L, other.measured(200_000))
    assertEquals("what waited keeps its clock", 100_350L, late.measured(200_000))
    assertEquals(170_000L, a.arrived(chunk(2, 0, 50), 170_000).measured(200_000)) // the scanner was restarted
  }

  @Test fun `what waits is limited in number and in size`() {
    val a = Arrivals()
    fun room(queue: Waiting): Boolean {
      val t = Thread { try { queue.put(a.arrived(chunk(1, 0, 0), 0)) } catch (_: InterruptedException) { } }
      t.start()
      t.join(300)
      return !t.isAlive.also { t.interrupt(); t.join() }
    }
    val few = Waiting(1_000_000) { 2 }
    assertTrue(room(few) && room(few))
    assertFalse(room(few))
    assertEquals(2, few.size)
    few.take(1)
    assertTrue(room(few))
    val small = Waiting(130) { 100 } // two chunks without content have 112 bytes
    assertTrue(room(small) && room(small))
    assertFalse(room(small))
    small.clear()
    assertNull(small.take(1))
    assertTrue(room(small))
    assertTrue("a large one alone is let through", room(Waiting(10) { 100 }))
  }

  @Test fun `half a message is not used`() {
    val p = ChunkPlace()
    assertFalse(p.accept(message("MLC1", 1, 5)))
    assertFalse(p.accept(message("MLG1", 1)))
    assertTrue(p.accept(chunk(1, 5, 0)))
  }

  @Test fun `nothing calculated during a recording is told, repeated, and ended`() {
    val s = Stopped()
    val check = JSONObject("""{"min_s": 10, "clear_s": 1, "repeat_s": 60}""")
    fun run(from: Int, to: Int, should: Boolean = true, good: Boolean = false) = (from until to).mapNotNull { t ->
      if (good) s.calculated()
      s.look(t * 1000L, should, check)?.let { it to t }
    }
    assertEquals(emptyList<Any>(), run(0, 100, should = false))
    assertEquals("never began", listOf("begin" to 110, "repeat" to 170), run(100, 200))
    assertEquals(listOf("end" to 201), run(200, 300, good = true))
    assertEquals("a short pause", emptyList<Any>(), run(300, 309))
    assertEquals(emptyList<Any>(), run(309, 320, good = true))
    assertEquals(listOf("begin" to 330), run(320, 335))
    assertEquals("the recording ended", listOf("end" to 335), run(335, 340, should = false))
    s.gaveUp()
    assertEquals("nothing to wait for", listOf("begin" to 340), run(340, 345))
  }

  @Test fun `failures are followed by longer pauses and then by none`() {
    val a = Attempts()
    assertEquals(listOf(2000L, 4000L, 8000L, 16_000L, 32_000L, null), (1..6).map { a.pause(1_000_000L + it) })
    assertEquals(2000L, a.pause(3_000_000L)) // it went well for a while
  }

  private val settings = JSONObject("""{"where": "phone", "quality": "fast", "stream": {"linger_s": 5}, "trial": {"minutes": 30}, "rest": {"spread_dps": 5, "enough_s": 3, "hints": true}, "loops": {"automatic": false, "agree_m": 0.25}, "maps": {"keep": 10},
    "checks": {"lost": {"on": true, "speed_mps": 4, "min_s": 0, "show": true, "sound": true, "vibrate": true, "notify": false},
      "stopped": {"on": true, "min_s": 10, "show": true, "sound": true, "vibrate": true, "notify": true}}}""")
  private fun with(change: (JSONObject) -> Unit) = JSONObject(settings.toString()).also(change)

  @Test fun `a straightened map takes the place of the old one`() {
    val kept = Kept()
    val mine = kept.clear()
    val reader = kept.Reader()
    kept.add(mine, message("MPX1"))
    kept.add(mine, message("MPP1", 1))
    assertEquals(listOf("MPX1", "MPP1"), listOf(reader.next(0)!!, reader.next(0)!!).map { Messages.kind(it) })
    val map = reader.map
    val then = kept.replace(mine, message("MPX1") + message("MPP1", 2))
    kept.add(mine, message("MPP1", 3)) // of the old one
    kept.add(then, message("MPP1", 4))
    assertArrayEquals(message("MPX1") + message("MPP1", 2), reader.next(0))
    assertArrayEquals(message("MPP1", 4), reader.next(0))
    assertNull(reader.next(1))
    assertEquals("the view stays where it is", map, reader.map)
    assertEquals("ended meanwhile", mine, kept.replace(mine, message("MPX1")))
    kept.add(kept.clear(), message("MPX1"))
    reader.next(0)
    assertNotEquals("a new one", map, reader.map)
  }

  @Test fun `a map that became too large is kept without the points it gave up`() {
    val kept = Kept()
    val mine = kept.clear()
    fun points(kind: String, place: List<Int>, vararg at: List<Int>) = message(kind, *place.toIntArray(), *at.flatMap { (x, y, z) -> listOf((x and 0xFFFF) or (y shl 16), (z and 0xFFFF) or (255 shl 16)) }.toIntArray())
    // the ranks that the scanner and the views calculate: 0, 228, 50, 21; and far away 29
    val near = points("MPM1", emptyList(), listOf(0, 0, 0), listOf(8, 0, 0), listOf(-1, -1, -1), listOf(100, -250, 30))
    val far = points("MPM2", listOf(120000, -100000, 0), listOf(3456, 1235, 4321))
    kept.add(mine, message("MPX1") + near + message("MPP1", 1))
    kept.add(mine, far)
    val reader = kept.Reader()
    reader.next(0)
    kept.add(mine, near + message("MPS1", 1))
    val less = points("MPM1", emptyList(), listOf(0, 0, 0), listOf(-1, -1, -1), listOf(100, -250, 30))
    assertArrayEquals("one that reads goes on where it was", far, reader.next(0))
    assertArrayEquals(less + message("MPS1", 1), reader.next(0))
    kept.add(mine, message("MPS1", 3))
    val late = kept.Reader()
    assertArrayEquals(message("MPX1") + points("MPM1", emptyList(), listOf(0, 0, 0), listOf(100, -250, 30)) + message("MPP1", 1), late.next(0))
    assertArrayEquals(far, late.next(0))
    kept.add(mine, message("MPS1", 4))
    assertArrayEquals(message("MPM2", 120000, -100000, 0), kept.Reader().run { next(0); next(0) })
  }

  @Test fun `a time of the phone is found on the lidar's clock`() {
    val clock = LidarClock()
    assertNull(clock.lidar(5000))
    clock.arrived(100, 5300)
    clock.arrived(200, 5230) // the quickest
    assertEquals(170L, clock.lidar(5200))
    assertEquals(5200L, clock.at(170, 9000))
  }

  @Test fun `maps are kept, limited, and forgotten with their recording`() {
    val folder = File(System.getProperty("java.io.tmpdir"), "maps-${System.nanoTime()}")
    val maps = EarlierMaps(folder)
    assertEquals("[]", maps.list())
    fun save(survey: String, size: Int, keep: Int = 10, bytes: Long = 100_000) {
      maps.save(JSONObject().put("survey", survey).put("name", "Left / right").put("metres", 12.5), ByteArray(size) { (it * 31 % 251).toByte() }, keep, bytes)
      File(folder, java.net.URLEncoder.encode(survey, "UTF-8") + ".map").setLastModified(1_000_000_000L + 10_000 * survey.last().code)
    }
    save("a/1", 1000)
    save("a/2", 2000)
    assertEquals(2000, maps.read("a/2")!!.size)
    assertArrayEquals(ByteArray(1000) { (it * 31 % 251).toByte() }, maps.read("a/1"))
    val list = JSONArray(maps.list())
    assertEquals(listOf("a/2", "a/1"), (0..1).map { list.getJSONObject(it).getString("survey") })
    assertEquals("Left / right", list.getJSONObject(0).getString("name"))
    save("a/3", 1000, keep = 2)
    assertNull("the oldest went", maps.read("a/1"))
    assertTrue(maps.forget("a/2"))
    assertNull(maps.read("a/2"))
    File(folder, "x.map").writeBytes(byteArrayOf(0, 90, 1))
    assertEquals(1, JSONArray(maps.list()).length())
    assertNull(maps.read("x"))
    save("a/4", 1000, bytes = 1)
    assertEquals("too large", "[]", maps.list())
    // one that fails leaves nothing behind, nor what a phone without power left
    File(folder, "old.map.new").writeBytes(ByteArray(9))
    File(folder, java.net.URLEncoder.encode("a/5", "UTF-8") + ".map/in the way").mkdirs()
    assertThrows(IOException::class.java) { maps.save(JSONObject().put("survey", "a/5"), ByteArray(9), 10, 1000) }
    assertEquals(emptyList<String>(), folder.list()!!.filter { it.endsWith(".new") })
    // whatever is wrong with the earlier map, a new one can begin
    save("a/6", 1000)
    var taken = 0
    assertTrue(maps.give("a/6") { taken = it.size })
    assertEquals(1000, taken)
    assertFalse(maps.give("a/7") { taken = -1 })
    assertFalse(maps.give("x") { taken = -1 })
    assertFalse(maps.give("a/6") { throw IllegalArgumentException("this map is of another version") })
    assertFalse(maps.give("a/6") { throw OutOfMemoryError() })
    assertEquals(1000, taken)
    folder.deleteRecursively()
  }

  @Test fun `only what the calculation uses begins a new map`() {
    val now = Values.calculation(settings)
    fun lost(o: JSONObject) = o.getJSONObject("checks").getJSONObject("lost")
    assertEquals(now, Values.calculation(with { lost(it).put("sound", false).put("on", false) }))
    assertEquals(now, Values.calculation(with { it.getJSONObject("trial").put("minutes", 2) }))
    assertEquals(now, Values.calculation(with { it.getJSONObject("rest").put("hints", false).put("enough_s", 5) }))
    assertEquals(now, Values.calculation(with { it.getJSONObject("loops").put("automatic", true); it.getJSONObject("maps").put("keep", 0) }))
    assertFalse(now == Values.calculation(with { it.getJSONObject("rest").put("spread_dps", 3) }))
    assertFalse(now == Values.calculation(with { it.getJSONObject("loops").put("agree_m", 0.1) }))
    assertEquals(now, Values.calculation(with { it.getJSONObject("checks").getJSONObject("stopped").put("min_s", 30) }))
    assertFalse(now == Values.calculation(with { it.put("quality", "precise") }))
    assertFalse(now == Values.calculation(with { lost(it).put("speed_mps", 5) }))
  }

  @Test fun `how a problem is told can change while a map grows`() {
    val changes = JSONObject(Values.everyCheck("""{"checks": {"lost": {"on": false, "speed_mps": 5}}}""", settings)).getJSONObject("checks")
    assertTrue(changes.getJSONObject("lost").getBoolean("on") && changes.getJSONObject("stopped").getBoolean("on"))
    assertEquals(5, changes.getJSONObject("lost").getInt("speed_mps"))
    val e = JSONObject("""{"kind": "lost", "sound": true, "notify": true}""")
    assertTrue(Values.told(e, with { it.getJSONObject("checks").getJSONObject("lost").put("sound", false) }))
    assertFalse(e.getBoolean("sound") || e.getBoolean("notify"))
    assertFalse(Values.told(e, with { it.getJSONObject("checks").getJSONObject("lost").put("on", false) }))
  }

  @Test fun `settings of another version lose only what does not fit`() {
    val check = { text: String -> // as the calculation does it: unknown names and wrong values are refused
      val o = JSONObject(text)
      for (name in o.keys()) require(name in setOf("where", "quality", "checks")) { "$name: is not known" }
      o.optJSONObject("checks")?.optJSONObject("weak")?.let { require(it.optDouble("matched_share", 0.3) <= 1) { "too much" } }
      Unit
    }
    val (rest, dropped) = Values.fitting("""{"where": "phone", "old": 3, "checks": {"weak": {"matched_share": 7, "sound": false}}, "gone": {"a": {"b": 1}}}""", check)
    assertEquals("phone", JSONObject(rest).getString("where"))
    assertFalse(JSONObject(rest).getJSONObject("checks").getJSONObject("weak").getBoolean("sound"))
    assertEquals(setOf("old", "checks.weak.matched_share", "gone.a.b"), dropped.toSet())
    check(rest)
    assertEquals("{}" to listOf("all"), Values.fitting("no JSON", check))
  }

  @Test fun `whether the way is followed comes from the last chunk if it says so`() {
    assertTrue(Follow.following(JSONObject("""{"map_cells": 5, "placed": 1}""")))
    assertFalse(Follow.following(JSONObject("""{"map_cells": 5, "placed": 0}""")))
    assertTrue(Follow.following(JSONObject("""{"map_cells": 5}""")))
    assertFalse(Follow.following(JSONObject("""{"map_cells": 0}""")))
  }

  @Test fun `a notification that is over says what happened and when`() {
    val at = java.util.Calendar.getInstance().apply { set(2026, 0, 5, 14, 5, 30) }.timeInMillis
    assertEquals("Tracking was lost at 14:05, following again.", afterwards("lost", "Tracking lost. Go back", at, true))
    assertEquals("Tracking was lost at 14:05.", afterwards("lost", "", at, false)) // the recording ended
    assertEquals("The map was tilted at 14:05.", afterwards("tilt", "Map tilted by 5 degrees.", at, false))
    assertEquals("At 14:05: Gap in the data. It is over.", afterwards("gap", "Gap in the data.", at, true))
  }

  @Test fun `a full phone costs the file of events, not the app`() {
    val folder = File.createTempFile("events", "").apply { delete(); mkdir() }
    try {
      val file = File(folder, "gone/events.jsonl") // cannot be written, as its folder does not exist
      val failures = ArrayList<IOException>()
      val log = EventLog(file) { failures += it }
      log.add("""{"id":1}""")
      assertEquals(1, failures.size)
      file.parentFile!!.mkdir()
      file.writeText("""{"id":""") // what fitted before the phone was full
      log.add("""{"id":2}""")
      assertEquals(1, failures.size)
      for (l in listOf(log, EventLog(file))) assertEquals(listOf(1, 2), JSONArray(l.all()).let { a -> (0 until a.length()).map { a.getJSONObject(it).getInt("id") } })
    } finally {
      folder.deleteRecursively()
    }
  }

  @Test fun `half a line at the end does not damage the next one`() {
    val file = File.createTempFile("events", ".jsonl")
    try {
      file.writeText("{\"id\":1}\n{\"id\":")
      EventLog(file).add("""{"id":2}""")
      assertEquals(2, JSONArray(EventLog(file).all()).length())
    } finally {
      file.delete()
    }
  }

  @Test fun `the file of events stays bounded and survives half a line`() {
    val file = File.createTempFile("events", ".jsonl")
    try {
      val log = EventLog(file)
      for (i in 1..EventLog.MOST * 2) log.add("""{"id":$i}""")
      assertTrue(file.readLines().size <= EventLog.MOST * 5 / 4)
      file.appendText("""{"id":""")
      val again = JSONArray(EventLog(file).all())
      assertEquals(EventLog.MOST * 2, again.getJSONObject(again.length() - 1).getInt("id"))
    } finally {
      file.delete()
    }
  }

  @Test fun `the report of a trial has what was measured`() {
    val spread = { m: Double -> JSONObject().put("median", m).put("p95", m * 2).put("worst", m * 3) }
    fun result(preset: String) = JSONObject().put("preset", preset).put("faster", 3.21).put("ms", spread(20.0)).put("cpu_ms", spread(18.0))
      .put("error_m", JSONObject().put("mean", 0.031).put("most", 0.08))
    val slice = { at: Double, heat: Int -> result("balanced").put("at_s", at).put("behind_s", 0.1).put("heat", heat).put("battery", 80).put("batteryC", 31.5).put("memoryMb", 210.0) }
    val o = JSONObject().put("phone", "Test T1").put("android", "16").put("cores", 8).put("app", "1").put("prepareS", 40.0)
      .put("races", JSONArray().put(result("fast"))).put("paced", "balanced")
      .put("slices", JSONArray().put(slice(15.0, 0)).put(slice(30.0, 2)).put(slice(75.0, 1)))
      .put("total", result("x").put("seconds", 75).put("behind_events", 1).put("behind_most_s", 3.5).put("changes", JSONArray()))
    val unfinished = TrialReport.text(o)
    assertTrue(unfinished, unfinished.contains("Not finished yet"))
    val text = TrialReport.text(o.put("ended", "Finished"))
    for (part in listOf("Test T1, Android 16", "fast: 3.2 times faster", "median 20.0, 95 % 40.0, worst 60.0 ms", "3.1 cm on average, at most 8.0 cm",
      "behind: 1 times, at most 3.5 s", "at most moderate", "at most 31.5 °C", "at most 210 MB", "Finished")) assertTrue("$part in\n$text", text.contains(part))
    val more = o.put("chamber", result("balanced").put("points", 17000)).put("slices", JSONArray().put(slice(15.0, 0).put("screen", false).put("saver", true).put("charging", true)))
    val new = TrialReport.text(more)
    for (part in listOf("17000 points per chunk", "off  on  yes  balanced", "°C, charging")) assertTrue("$part in\n$new", new.contains(part))
  }

  @Test fun `a report without a single result can still be written`() {
    val nothing = { JSONObject().put("preset", "fast").put("faster", 0).put("ms", JSONObject.NULL).put("cpu_ms", JSONObject.NULL) }
    val text = TrialReport.text(JSONObject().put("races", JSONArray().put(nothing())).put("slices", JSONArray().put(nothing().put("at_s", 15))).put("total", nothing()))
    assertTrue(text, text.contains("fast: – times") && text.contains("median –, 95 % –, worst – ms") && text.contains("0.3  –  –  –"))
  }

  @Test fun `where the scanner was at some time`() {
    fun message(kind: String, vararg v: Number): ByteArray {
      val b = java.nio.ByteBuffer.allocate(8 + 4 * v.size).order(java.nio.ByteOrder.LITTLE_ENDIAN).put(kind.toByteArray()).putInt(4 * v.size)
      v.forEach { if (it is Float) b.putFloat(it) else b.putInt(it.toInt()) }
      return b.array()
    }
    fun pose(status: Int, x: Float) = message("MPP1", 0, 0, status, 0, x, 2f, 3f, 0f, 0f, 0f, 1f, 9f)
    fun read(m: ByteArray) = MapMessage.read(DataInputStream(m.inputStream()))
    val all = message("MPX1") + pose(1, 5f) + message("MPM1", 1, 2) + pose(1, 6f) + message("MPM1")
    assertEquals(pose(1, 6f).toList(), Messages.last(all, "MPP1")!!.toList())
    assertNull(Messages.last(message("MPM1", 1, 2), "MPP1"))
    assertNull(Messages.last(ByteArray(5), "MPP1"))
    assertNull(Messages.last(pose(1, 1f).copyOf(30), "MPP1"))
    val here = Here(3000, 60_000)
    assertNull(here.at(0))
    here.step(read(pose(1, 5f)), 1000)
    assertEquals(listOf(5.0, 2.0, 3.0), here.at(3999))
    assertNull("not calculated yet", here.at(4000))
    here.step(read(message("MPM1", 1, 2)), 5000)
    here.step(read(pose(1, 7f)), 5000)
    assertEquals("where it was then, not where it is now", 5.0, here.at(2000)!![0], 0.0)
    assertEquals(7.0, here.at(4000)!![0], 0.0)
    here.step(read(pose(3, 7f)), 6000)
    assertNull("lost", here.at(6000))
    // ten in a second, on a phone that is 10 s behind
    here.clear()
    for (i in 0..600) here.step(read(pose(1, i / 10f)), 100_000L + 100 * i)
    assertNull("not calculated yet", here.at(170_000))
    for (t in 100_000L..160_000L step 700) assertEquals((t - 100_000) / 1000.0, here.at(t)!![0], 0.21)
    here.clear()
    here.step(read(pose(1, 1f)), 8000)
    here.step(read(pose(1, 1f)), 70_000)
    assertNull("too long ago", here.at(8000))
    here.step(read(message("MPX1")), 70_000)
    assertNull("a new map", here.at(70_000))
  }

  @Test fun `the way that the scanner sends is known by the time of the lidar`() {
    val here = HereFromScanner()
    fun pose(ms: Long, status: Int = 1) = MapMessage.Pose(status, 0, FloatArray(16).also { it[12] = ms / 1000f }, 0f, ms) // 1 m/s
    val phone = 5_000_000L // the uptime of the phone when the lidar's clock was 0
    fun check(from: Long, to: Long) = (from..to step 300).forEach { assertEquals("$it", it / 1000.0, here.at(phone + it)!![0], 0.61) }
    here.step(MapMessage.New(1), phone + 100_000)
    for (s in 0..99) here.step(pose(s * 1000L), phone + 100_000) // the way so far, at once
    assertNull("not all of it has come", here.at(phone + 100_000))
    for (i in 1..100) here.step(pose(99_000 + 100L * i), phone + 99_000 + 100L * i + 50)
    check(60_000, 109_000)
    assertNull("not yet", here.at(phone + 111_000))
    for (i in 1..100) here.step(pose(109_000 + 100L * i), phone + 119_500) // a gap in the WiFi, then all at once
    check(105_000, 119_000)
    here.step(MapMessage.New(1), phone + 200_000) // the link was lost for longer
    for (s in 0..199) here.step(pose(s * 1000L), phone + 200_000)
    here.step(pose(199_900), phone + 200_000) // the last place, which can be old
    assertNull("not sure yet", here.at(phone + 199_900))
    here.step(pose(200_000), phone + 200_100)
    check(119_000, 199_900)
    here.step(pose(200_100, 3), phone + 200_200)
    assertNull("lost", here.at(phone + 200_200))
    here.step(pose(5000), phone + 201_000)
    assertNull("the clock was set back", here.at(phone + 150_000))
    here.clear()
    for (ms in listOf(1000L, 2000, 3000, 3900)) here.step(pose(ms), phone + 64_000) // the calculation has been silent for a minute
    assertNull("only old places", here.at(phone + 64_000))
  }
}
