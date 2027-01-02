package io.github.apgeo.scannerlink

import org.json.JSONArray
import org.json.JSONObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class LinkTest {
  private val policy = AlertPolicy(60_000)

  private fun status(state: String, vararg alerts: Triple<String, String, String?>) = JSONObject().put("state", state).put("alerts",
    JSONArray(alerts.map { (code, severity, lidar) ->
      JSONObject().put("code", code).put("severity", severity).put("message", "text of $code").put("lidar", lidar ?: JSONObject.NULL)
    }))

  private fun keys(notices: List<Notice>) = notices.map { (if (it is Notice.Show) "+" else "-") + it.key }

  @Test fun `the app was ended in a recording, and the scanner is not heard any more`() {
    val again = AlertPolicy(60_000, busy = true)
    assertTrue(again.isBusy && again.isAtRisk)
    assertEquals(emptyList<Notice>(), again.onLost(1_000))
    assertEquals(listOf("+link_lost"), keys(again.onLost(61_000)))
    assertEquals(emptyList<Notice>(), policy.onLost(1_000) + policy.onLost(61_000)) // nothing ran
    assertEquals(listOf("-link_lost"), keys(again.onStatus(status("idle"))))
    assertFalse(again.isBusy || again.isAtRisk)
  }

  @Test fun `no contact is told once for a recording, however often Android ends the app`() {
    val first = AlertPolicy(60_000, busy = true)
    first.onLost(1_000)
    assertFalse(first.isLostTold)
    first.onLost(61_000)
    assertTrue(first.isLostTold)
    val again = AlertPolicy(60_000, busy = true, lostTold = true)
    assertEquals(emptyList<Notice>(), again.onLost(1_000) + again.onLost(3_600_000))
    assertTrue(again.isBusy && again.isLostTold)
    assertEquals(listOf("-link_lost"), keys(again.onStatus(status("recording")))) // it may still be there from before
    assertFalse(again.isLostTold)
    again.onLost(4_000_000)
    assertEquals(listOf("+link_lost"), keys(again.onLost(4_060_000)))
    assertFalse(AlertPolicy(60_000, busy = false, lostTold = true).isLostTold)
  }

  @Test fun `every state has a label and no notice`() {
    for (state in AlertPolicy.LABELS.keys) {
      assertEquals(emptyList<Notice>(), policy.onStatus(status(state)))
      assertEquals(AlertPolicy.LABELS[state], policy.summary)
    }
  }

  @Test fun `an alert is announced once, removed, and announced again when it returns`() {
    val failed = status("recording", Triple("save_failed", "critical", null))
    assertEquals(listOf("+save_failed"), keys(policy.onStatus(failed)))
    assertTrue(policy.summary.contains("text of save_failed"))
    assertEquals(emptyList<String>(), keys(policy.onStatus(failed)))
    assertEquals(listOf("-save_failed"), keys(policy.onStatus(status("recording"))))
    assertEquals(listOf("+save_failed"), keys(policy.onStatus(failed)))
  }

  @Test fun `an alert that gets worse is announced again, once`() {
    assertEquals(listOf("+lidar_hot"), keys(policy.onStatus(status("recording", Triple("lidar_hot", "warning", null)))))
    val worse = status("recording", Triple("lidar_hot", "critical", null))
    assertTrue((policy.onStatus(worse).single() as Notice.Show).urgent)
    assertEquals(emptyList<Notice>(), policy.onStatus(worse))
    assertEquals(listOf("-lidar_hot"), keys(policy.onStatus(status("recording"))))
    assertEquals(listOf("+lidar_hot"), keys(policy.onStatus(worse)))
  }

  @Test fun `severity and lidar are kept apart`() {
    val notices = policy.onStatus(status("recording", Triple("lidar_lost", "critical", "A"), Triple("lidar_lost", "critical", "B"),
      Triple("hot", "warning", null), Triple("limited_status", "warning", null)))
    assertEquals(listOf("+lidar_lost:A", "+lidar_lost:B", "+hot"), keys(notices))
    assertEquals(listOf(true, true, false), notices.map { (it as Notice.Show).urgent })
  }

  @Test fun `link lost during a recording is announced after the set time and never as stopped`() {
    policy.onStatus(status("recording"))
    assertEquals(emptyList<Notice>(), policy.onLost(1_000))
    assertTrue(policy.summary.contains("continues"))
    assertEquals(emptyList<Notice>(), policy.onLost(60_999))
    val notice = policy.onLost(61_000).single() as Notice.Show
    assertTrue(notice.urgent && !notice.text.contains("stopped"))
    assertEquals(emptyList<Notice>(), policy.onLost(90_000))
    assertEquals(listOf("-link_lost"), keys(policy.onStatus(status("recording"))))
    assertEquals(emptyList<Notice>(), policy.onLost(100_000))
  }

  private fun shown(state: String, vararg codes: String, recording: Boolean = false, severity: String = "critical") =
    policy.onStatus(status(state, *codes.map { Triple(it, severity, null) }.toTypedArray()).put("recording", if (recording) JSONObject() else JSONObject.NULL))
      .filterIsInstance<Notice.Show>().associate { it.code to it.atRisk }

  @Test fun `only what is critical and concerns a recording puts it at risk`() {
    assertEquals(mapOf("lidar_lost" to false), shown("idle", "lidar_lost"))
    assertEquals(mapOf("save_failed" to true), shown("recording", "lidar_lost", "save_failed", recording = true))
    assertEquals(mapOf("hot" to false), shown("recording", "hot", recording = true, severity = "warning"))
    shown("saving")
    shown("idle")
    assertEquals(mapOf("storage_missing" to false), shown("idle", "storage_missing"))
  }

  @Test fun `a recording that broke off is at risk until the scanner is well again`() {
    shown("recording", recording = true)
    assertEquals(mapOf("stopped_unexpectedly" to true), shown("lidar_error", "stopped_unexpectedly"))
    assertEquals(mapOf("lidar_lost" to true), shown("lidar_error", "stopped_unexpectedly", "lidar_lost"))
    shown("idle")
    assertEquals(mapOf("lidar_lost" to false), shown("lidar_error", "lidar_lost"))
    shown("recording", recording = true)
    assertEquals(mapOf("stopped_unexpectedly" to true), shown("idle", "stopped_unexpectedly"))
    shown("recording", recording = true)
    shown("offline")
    assertEquals(mapOf("controller_restarted" to true), shown("starting", "controller_restarted"))
  }

  @Test fun `an alert says its code and since when, whichever lidar it is`() {
    val s = status("recording", Triple("lidar_lost", "critical", "A"))
    s.getJSONArray("alerts").getJSONObject(0).put("since_s", 12.5)
    val n = policy.onStatus(s).single() as Notice.Show
    assertEquals("lidar_lost:A lidar_lost 12.5", "${n.key} ${n.code} ${n.sinceS}")
    policy.onLost(0)
    assertTrue((policy.onLost(60_000).single() as Notice.Show).atRisk)
  }

  @Test fun `waking the lidar belongs to the recording`() {
    policy.onStatus(status("waking"))
    assertTrue(policy.isBusy)
    policy.onLost(0)
    assertEquals(listOf("+link_lost"), keys(policy.onLost(60_000)))
  }

  @Test fun `an error in the middle of a recording is still a recording`() {
    policy.onStatus(status("offline").put("recording", JSONObject()))
    assertTrue(policy.isBusy)
    policy.onLost(0)
    assertEquals(listOf("+link_lost"), keys(policy.onLost(60_000)))
    policy.onStatus(status("offline").put("recording", JSONObject.NULL))
    assertTrue(!policy.isBusy)
  }

  @Test fun `another time for the alert is not another scanner`() {
    val t = Target("http://a:1", "t", "net", "p", 60_000)
    assertTrue(t.isSame(t.copy(linkLostAfterMs = 30_000)))
    assertTrue(!t.isSame(t.copy(ssid = "other")) && !t.isSame(null))
  }

  @Test fun `link lost while idle is not announced`() {
    policy.onStatus(status("idle"))
    policy.onLost(0)
    assertEquals(emptyList<Notice>(), policy.onLost(10_000_000))
  }

  @Test fun `an alert that ended while the link was lost is removed`() {
    policy.onStatus(status("recording", Triple("no_new_file", "critical", null)))
    policy.onLost(0)
    policy.onLost(70_000)
    assertEquals(setOf("-link_lost", "-no_new_file"), keys(policy.onStatus(status("idle"))).toSet())
  }

  @Test fun `events are read with and without space, several lines and comments`() {
    val got = mutableListOf<Pair<String, String>>()
    EventReader("event: status\ndata: {\"a\":1}\n\n: comment\n\nevent:alert\ndata:x\ndata: y\n\ndata: cut".reader().buffered())
      .forEach { kind, data -> got += kind to data }
    assertEquals(listOf("status" to "{\"a\":1}", "alert" to "x\ny"), got)
  }

  @Test fun `target is read with and without WiFi`() {
    val t = Target.parse("""{"url":"http://10.0.0.1:8080/","token":"t","ssid":null}""")
    assertEquals(Target("http://10.0.0.1:8080", "t", null, null, 60_000), t)
    assertEquals("net", Target.parse("""{"url":"u","token":"t","ssid":"net","password":"p","linkLostAfterS":30}""").ssid)
  }

  @Test fun `live picture as sent by the gateway is read`() {
    // made by gateway/tests: two points, 3 packets missed, gravity (0.1, 0, 0.995)
    val hex = "4d5043310200000015cd5b070000000000000300" + "64000000e3030000" + "0a00ecff1e002500" + "ff7f0080000001" + "00"
    val bytes = hex.chunked(2).map { it.toInt(16).toByte() }.toByteArray()
    val m = LiveMessage.read(java.io.DataInputStream(bytes.inputStream()))
    assertEquals(listOf(2, 0, 3), listOf(m.count, m.lidar, m.missed))
    assertEquals(0.995f, m.gravity[2], 1e-6f)
    assertEquals(listOf<Short>(10, -20, 30), List(3) { m.points.getShort(2 * it) })
    assertEquals(37, m.points.get(6).toInt())
    assertEquals("http://10.55.0.1:8081", LiveMessage.address("http://10.55.0.1:8080"))
  }

  @Test fun `levelling turns the measured up to up`() {
    for (g in listOf(floatArrayOf(0f, 0f, 1f), floatArrayOf(0.5f, -0.3f, 0.8f), floatArrayOf(0f, 0f, -1f), floatArrayOf(1f, 0f, 0f))) {
      val m = LiveMessage.level(g)
      val length = Math.sqrt(g.sumOf { (it * it).toDouble() }).toFloat()
      val out = List(3) { row -> (0..2).sumOf { (m[4 * it + row] * g[it] / length).toDouble() }.toFloat() }
      assertEquals(0f, out[0], 1e-5f)
      assertEquals(0f, out[1], 1e-5f)
      assertEquals(1f, out[2], 1e-5f)
    }
    assertEquals(1f, LiveMessage.level(floatArrayOf(0f, 0f, 0f))[0], 0f)
  }

  @Test fun `way and map are read`() {
    val b = java.nio.ByteBuffer.allocate(8 + 56 + 8 + 8).order(java.nio.ByteOrder.LITTLE_ENDIAN)
    b.put("MPX1".toByteArray()).putInt(0).put("MPP1".toByteArray()).putInt(48).putLong(5).putInt(3).putInt(2)
    val half = Math.sqrt(0.5).toFloat() // a quarter turn to the left
    for (v in listOf(1f, 2f, 3f, 0f, 0f, half, half, 9.5f)) b.putFloat(v)
    b.put("MPM1".toByteArray()).putInt(8).putShort(-100).putShort(7).putShort(8).putShort(255)
    val input = java.io.DataInputStream(b.array().inputStream())
    assertEquals(MapMessage.New(null), MapMessage.read(input))
    val pose = MapMessage.read(input) as MapMessage.Pose
    assertEquals(listOf(3, 2), listOf(pose.status, pose.breaks))
    assertEquals(9.5f, pose.walked, 0f)
    org.junit.Assert.assertArrayEquals(floatArrayOf(0f, 1f, 0f, 0f, -1f, 0f, 0f, 0f, 0f, 0f, 1f, 0f, 1f, 2f, 3f, 1f), pose.pose, 1e-6f)
    val points = MapMessage.read(input) as MapMessage.Points
    assertEquals(8, points.points.capacity())
    assertEquals(-100, points.points.order(java.nio.ByteOrder.LITTLE_ENDIAN).getShort(0).toInt())
  }

  @Test fun `messages of large maps are read, and wrong sizes refused`() {
    fun message(kind: String, vararg body: Int) = java.nio.ByteBuffer.allocate(8 + 4 * body.size).order(java.nio.ByteOrder.LITTLE_ENDIAN)
      .put(kind.toByteArray()).putInt(4 * body.size).apply { body.forEach { putInt(it) } }.array()
    fun read(bytes: ByteArray) = MapMessage.read(java.io.DataInputStream(bytes.inputStream()))
    assertEquals(MapMessage.New(0x80000001, 7), read(message("MPX2", 0x80000001.toInt(), 7)))
    assertEquals(2, (read(message("MPS1", 2)) as MapMessage.Thin).step)
    val far = read(message("MPM2", 40000, -20000, 0, 0x0002FFF9, 0)) as MapMessage.Points
    assertEquals(listOf(40000, -20000, 0), far.place.toList())
    val tiles = Tiles(100).apply { add(far.points, far.place) }
    assertEquals(listOf(39993, -19998, 0), List(3) { tiles.all.values.single().at(0, it) })
    for (bad in listOf(message("MPX2", 1), message("MPS1", 1, 2), message("MPS1", 32), message("MPS1", -1), message("MPM2", 1, 2), message("MPM2", 1, 2, 3, 4), message("MPM1", 1), message("XXXX")))
      org.junit.Assert.assertThrows(java.io.IOException::class.java) { read(bad) }
  }
}
