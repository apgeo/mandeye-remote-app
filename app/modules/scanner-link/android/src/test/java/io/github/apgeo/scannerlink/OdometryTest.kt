package io.github.apgeo.scannerlink

import org.json.JSONArray
import org.json.JSONObject
import org.junit.Assert.assertArrayEquals
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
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
    assertTrue(p.accept(message("MLC1", -2, 5)))
    assertEquals("/v1/chunks?thin=0.1&samples=20&run=4294967294&from=6", p.path(0.1, 20))
    assertFalse(p.accept(message("MLC1", -2, 5)))
    assertTrue(p.accept(message("MLG1", -2, 6, 9)))
    assertTrue(p.accept(message("MLC1", -2, 10)))
    assertTrue("the scanner was restarted", p.accept(message("MLC1", 3, 0)))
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
    f.step(1.0, true, 51.0, 2)
    f.step(2.0, true, 53.0, 3)
    var r = JSONObject(f.of("a")!!)
    assertEquals(3.0, r.getDouble("walkedM"), 1e-9)
    assertEquals(1, r.getInt("losses"))
    assertEquals(1.0, r.getDouble("sinceS"), 1e-9)
    f.anew() // new map in the middle
    f.step(3.0, false, 0.0, 0)
    f.step(4.0, true, 0.0, 0)
    f.step(5.0, true, 2.0, 0)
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
    f.step(9.0, false, 0.0, 0)
    assertTrue(JSONObject(f.of("a")!!).isNull("sinceS"))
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
}
