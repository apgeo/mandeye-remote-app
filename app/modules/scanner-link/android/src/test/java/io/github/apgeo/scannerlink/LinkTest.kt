package io.github.apgeo.scannerlink

import org.json.JSONArray
import org.json.JSONObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

class LinkTest {
  private val policy = AlertPolicy(60_000)

  private fun status(state: String, vararg alerts: Triple<String, String, String?>) = JSONObject().put("state", state).put("alerts",
    JSONArray(alerts.map { (code, severity, lidar) ->
      JSONObject().put("code", code).put("severity", severity).put("message", "text of $code").put("lidar", lidar ?: JSONObject.NULL)
    }))

  private fun keys(notices: List<Notice>) = notices.map { (if (it is Notice.Show) "+" else "-") + it.key }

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
}
