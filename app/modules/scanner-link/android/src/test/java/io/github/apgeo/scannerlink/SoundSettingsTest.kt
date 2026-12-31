package io.github.apgeo.scannerlink

import org.json.JSONObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Assert.fail
import org.junit.Test
import java.io.File

class SoundSettingsTest {
  private val folder = File("src/main/assets/sounds")
  private val catalogue = SoundCatalogue(File(folder, "messages.json").readText())
  private fun settings(text: String?) = SoundSettings(catalogue, text)
  private val words = Part.Words("lidar_lost")

  @Test fun `every message has a group, words and files`() {
    val spec = File("../../../../api/openapi.yaml").readText()
    val codes = Regex("- (\\w+)").findAll(spec.substringAfter("AlertCode:").substringAfter("enum:").substringBefore("    Alert:")).map { it.groupValues[1] }.toSet()
    assertTrue(codes.size > 20)
    val way = catalogue.messages.keys.filter { it.startsWith("way_") }
    assertEquals(13, way.size)
    // "limited_status" is never announced, see AlertPolicy
    assertEquals(codes - "limited_status" + AlertPolicy.LINK_LOST, catalogue.messages.keys - way.toSet())
    assertEquals(6, catalogue.groups.size)
    for (m in catalogue.messages.values) {
      assertTrue(m.code, m.group in catalogue.groups && m.say.length in 5..60)
      assertTrue("no recording of ${m.code}", File(folder, "say/${m.code}.ogg").length() > 1000)
    }
    for (name in SoundSettings.BUILT_IN) assertTrue(name, File(folder, "$name.ogg").length() > 1000)
    assertEquals("each group is known by its sound", 6, catalogue.groups.values.map { it.sound }.filter { it in SoundSettings.BUILT_IN }.toSet().size)
    assertTrue("too large for the app", folder.walk().sumOf { it.length() } < 1_000_000)
  }

  @Test fun `as delivered, the sound of the group and then the words`() {
    assertEquals(listOf(Part.BuiltIn("two_tones"), words), settings(null).parts("lidar_lost", true))
    assertTrue(settings(null).vibrates("lidar_lost", true))
    assertEquals("{}", settings(null).text)
  }

  @Test fun `an unknown message sounds by how serious it is, without words`() {
    assertEquals(listOf(Part.BuiltIn("siren")), settings(null).parts("new_code", true))
    assertEquals(listOf(Part.BuiltIn("falling")), settings(null).parts("new_code", false))
  }

  @Test fun `without the voice the sound remains`() {
    assertEquals(listOf(Part.BuiltIn("two_tones")), settings("""{"voice": false}""").parts("lidar_lost", true))
  }

  @Test fun `a message differs from its group only where it says so`() {
    val s = settings("""{"groups": {"lidar": {"how": "silent", "sound": "trill", "vibrate": false}}, "messages": {"lidar_lost": {"how": "spoken"}, "imu_lost": {"how": "sound", "sound": "horn"}}}""")
    assertEquals(listOf(Part.BuiltIn("trill"), words), s.parts("lidar_lost", true))
    assertEquals(listOf(Part.BuiltIn("horn")), s.parts("imu_lost", true))
    assertEquals(emptyList<Part>(), s.parts("lidar_dirty", false))
    assertFalse(s.vibrates("lidar_lost", true))
    assertEquals(2, s.parts("hot", false).size)
  }

  @Test fun `own sounds belong to the group or the message, and have a built-in one instead`() {
    val s = settings("""{"groups": {"lidar": {"sound": "own"}, "disk": {"how": "sound", "sound": "phone", "title": "Argon"}}, "messages": {"imu_lost": {"sound": "phone"}}}""")
    assertEquals(listOf(Part.Own("own-lidar", "two_tones", 10_000), words), s.parts("lidar_lost", true))
    assertEquals(Part.Own("phone-imu_lost", "two_tones", 3_000), s.parts("imu_lost", true)[0])
    assertEquals(listOf(Part.Own("phone-disk", "horn", 10_000)), s.parts("storage_low", false))
  }

  @Test fun `damaged or old settings never stop a warning`() {
    for (text in listOf("", "{", "[]", "null", "3", """{"groups": 3, "messages": []}""", """{"groups": {"lidar": "x"}}""",
      """{"voice": "yes", "groups": {"lidar": {"how": "shout", "sound": "gone", "vibrate": 3}, "nothing": {"how": "silent"}}, "messages": {"lidar_lost": {"how": null, "sound": 7}}}""")) {
      assertEquals(text, listOf(Part.BuiltIn("two_tones"), words), settings(text).parts("lidar_lost", true))
      assertEquals(text, "{}", settings(text).text)
    }
    val rest = settings("""{"voice": false, "old": 1, "groups": {"lidar": {"how": "sound", "sound": "gone"}}}""")
    assertEquals("""{"voice":false,"groups":{"lidar":{"how":"sound"}}}""".let { JSONObject(it).toString() }, JSONObject(rest.text).toString())
  }

  @Test fun `everything for the screen`() {
    val all = settings("""{"on_silent": false, "groups": {"disk": {"vibrate": false}}, "messages": {"hot": {"how": "silent"}}}""").all()
    assertFalse(all.getBoolean("on_silent"))
    val disk = all.getJSONArray("groups").let { g -> (0 until g.length()).map { g.getJSONObject(it) } }.single { it.getString("id") == "disk" }
    assertEquals("spoken horn false", "${disk["how"]} ${disk["sound"]} ${disk["vibrate"]}")
    val messages = all.getJSONArray("messages").let { g -> (0 until g.length()).map { g.getJSONObject(it) } }
    assertEquals(35, messages.size)
    assertEquals("silent", messages.single { it["code"] == "hot" }["how"])
    assertEquals(JSONObject.NULL, messages.single { it["code"] == "throttled" }["how"])
  }

  @Test fun `names of files cannot lead elsewhere`() {
    assertEquals("own-lidar", SoundSettings.fileName("lidar", "own"))
    for ((place, kind) in listOf("../x" to "own", "" to "own", "lidar" to "x", "a/b" to "phone")) try {
      SoundSettings.fileName(place, kind)
      fail("$place $kind")
    } catch (_: IllegalArgumentException) {
    }
  }
}
