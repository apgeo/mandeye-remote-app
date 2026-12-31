package io.github.apgeo.scannerlink

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class SoundPolicyTest {
  /** Plays as the phone does, and keeps what was heard. */
  private inner class Phone(var length: Long = 4_000) {
    var now = 1_000_000L
    var voice = true
    var onSilent = true
    var blocked = false
    val silent = mutableSetOf<String>()
    val heard = mutableListOf<Heard>()
    var policy = make()
    private var ends = Long.MAX_VALUE
    private var next = 0L

    fun make() = SoundPolicy({ code, _ -> if (code in silent) emptyList() else listOfNotNull(Part.BuiltIn("horn"), if (voice) Part.Words(code) else null) },
      { onSilent }, { if (it.isEmpty()) 0 else length })

    fun look() {
      val step = policy.look(now, blocked)
      if (step.stop && ends != Long.MAX_VALUE) {
        heard.last().ms = now - heard.last().at
        ends = Long.MAX_VALUE
      }
      step.run?.let {
        assertEquals("nothing on top of something else", Long.MAX_VALUE, ends)
        heard += Heard(it.key, now, minOf(length, it.mostMs), it.loud, it.parts)
        ends = now + minOf(length, it.mostMs)
      }
      step.againMs?.let { assertTrue("waits for ever: $it", it >= 0) }
      next = step.againMs?.let { now + it } ?: Long.MAX_VALUE
    }

    fun go(ms: Long) {
      val until = now + ms
      look()
      while (minOf(ends, next) <= until) {
        val before = now
        now = maxOf(now, minOf(ends, next))
        if (ends <= now) {
          ends = Long.MAX_VALUE
          policy.finished(now)
        }
        look()
        assertTrue("does not go on", now > before || next > now)
      }
      now = until
    }

    fun critical(key: String, risk: Boolean = true, began: Long = now) = policy.announce(key, key.substringBefore(':'), true, risk, now, began)
    fun warning(key: String) = policy.announce(key, key, false, false, now)
    fun keys() = heard.map { it.key }
  }

  private class Heard(val key: String, val at: Long, var ms: Long, val loud: Boolean, val parts: List<Part>)

  private val phone = Phone()

  @Test fun `a warning sounds once, at the normal volume, sound first and then the words`() {
    phone.warning("hot")
    phone.go(120_000)
    assertEquals(listOf("hot"), phone.keys())
    assertFalse(phone.heard[0].loud)
    assertEquals(listOf(Part.BuiltIn("horn"), Part.Words("hot")), phone.heard[0].parts)
    assertFalse(phone.policy.isInsisting)
  }

  @Test fun `a critical warning in a recording is loud and repeated, but never beyond 20 seconds in all`() {
    for (length in listOf(700L, 1_000, 2_500, 4_000, 6_000, 9_000, 10_000, 13_000)) {
      val phone = Phone(length)
      val from = phone.now
      phone.critical("lidar_lost")
      phone.go(600_000)
      assertTrue(phone.heard.all { it.loud })
      assertTrue("$length: ${phone.heard.size}", phone.heard.size > 1 || length > 9_250)
      assertTrue("$length", phone.heard.last().run { at + ms } <= from + 20_000)
      assertTrue("$length: none is cut off", phone.heard.all { it.ms == length })
      assertFalse(phone.policy.isInsisting)
    }
  }

  @Test fun `outside a recording, or when that is switched off, a critical one sounds once and is not loud`() {
    phone.critical("lidar_lost", risk = false)
    phone.go(60_000)
    phone.onSilent = false
    phone.critical("save_failed")
    phone.go(60_000)
    assertEquals(listOf("lidar_lost" to false, "save_failed" to false), phone.heard.map { it.key to it.loud })
  }

  @Test fun `a tap ends it at once and for good`() {
    phone.critical("lidar_lost")
    phone.go(7_000)
    assertEquals(2, phone.heard.size)
    assertTrue(phone.policy.isInsisting)
    phone.policy.quiet()
    phone.go(120_000)
    assertEquals(2, phone.heard.size)
    assertEquals(1_500, phone.heard[1].ms)
    assertFalse(phone.policy.isInsisting)
  }

  @Test fun `a touch of the app ends what is repeated, but not in its first moment`() {
    phone.critical("lidar_lost")
    phone.go(900)
    phone.policy.touched(phone.now) // meant for something else
    phone.go(5_000)
    assertEquals(2, phone.heard.size)
    assertEquals(4_000, phone.heard[0].ms)
    phone.policy.touched(phone.now)
    phone.go(120_000)
    assertEquals(2, phone.heard.size)
    assertFalse(phone.policy.isInsisting)
  }

  @Test fun `a touch of the app does not end a second warning that has only just come`() {
    phone.critical("lidar_lost")
    phone.go(5_000)
    phone.critical("save_failed")
    phone.go(100)
    phone.policy.touched(phone.now)
    phone.go(60_000)
    assertEquals(listOf("lidar_lost") + List(3) { "save_failed" }, phone.heard.map { it.key })
    assertEquals(4_000, phone.heard[1].ms)
  }

  @Test fun `a touch of the app does not cut off what sounds only once`() {
    phone.warning("hot")
    phone.go(2_000)
    phone.policy.touched(phone.now)
    phone.go(60_000)
    assertEquals(listOf(4_000L), phone.heard.map { it.ms })
  }

  @Test fun `told again while it is repeated, it has no more than its 20 seconds`() {
    phone.critical("lidar_lost")
    for (i in 1..30) { // also in the pauses
      phone.go(700)
      phone.critical("lidar_lost")
    }
    phone.go(120_000)
    assertTrue("${phone.heard.size}", phone.heard.last().run { at + ms } - phone.heard[0].at <= 20_000)
  }

  @Test fun `heard if either volume would do`() {
    assertEquals(Volume.ALARM, Volume.of(true, 5, 5))
    assertEquals(Volume.ALARM, Volume.of(true, 5, 0))
    assertEquals(Volume.NOTIFICATION, Volume.of(true, 0, 5))
    assertEquals(null, Volume.of(true, 0, 0))
    assertEquals(Volume.NOTIFICATION, Volume.of(false, 0, 5))
    assertEquals(null, Volume.of(false, 5, 0))
  }

  @Test fun `a tap on one leaves the other`() {
    phone.critical("lidar_lost")
    phone.critical("save_failed")
    phone.go(5_000)
    phone.policy.quiet("save_failed")
    phone.go(60_000)
    assertEquals(1, phone.keys().count { it == "save_failed" })
    assertTrue(phone.keys().count { it == "lidar_lost" } > 1)
  }

  @Test fun `when the problem is over, what is being said is said to its end and not repeated`() {
    phone.critical("lidar_lost")
    phone.go(1_000)
    phone.policy.end("lidar_lost", phone.now)
    phone.go(60_000)
    assertEquals(listOf(4_000L), phone.heard.map { it.ms })
  }

  @Test fun `one that is over before its turn is not told any more`() {
    phone.warning("hot")
    phone.warning("throttled")
    phone.go(1_000)
    phone.policy.end("throttled", phone.now)
    phone.go(60_000)
    assertEquals(listOf("hot"), phone.keys())
  }

  @Test fun `what gets worse is told again, now loud`() {
    phone.warning("lidar_hot")
    phone.go(1_000)
    phone.critical("lidar_hot")
    phone.go(60_000)
    assertFalse(phone.heard[0].loud)
    assertEquals(1_000, phone.heard[0].ms)
    assertTrue(phone.heard.size > 2 && phone.heard.drop(1).all { it.loud })
  }

  @Test fun `critical ones come first, then the others in their order, then what is repeated`() {
    phone.warning("hot")
    phone.warning("throttled")
    phone.critical("lidar_lost")
    phone.critical("save_failed")
    phone.go(17_000)
    assertEquals(listOf("lidar_lost", "save_failed", "hot", "throttled"), phone.keys().take(4))
    phone.go(60_000)
    for (key in listOf("lidar_lost", "save_failed")) phone.heard.filter { it.key == key }.let { all -> assertTrue(all.last().run { at + ms } - all[0].at <= 20_000) }
  }

  @Test fun `a critical one interrupts a warning, which is told afterwards if it is still young`() {
    phone.warning("hot")
    phone.go(1_000)
    phone.critical("lidar_lost")
    phone.go(60_000)
    assertEquals(listOf("hot", "lidar_lost", "hot"), phone.keys().take(3))
    assertEquals(1_000, phone.heard[0].ms)
  }

  @Test fun `a critical one does not interrupt another one`() {
    phone.critical("lidar_lost")
    phone.go(1_000)
    phone.critical("save_failed")
    phone.go(5_000)
    assertEquals(listOf("lidar_lost" to 4_000L, "save_failed" to 4_000L), phone.heard.map { it.key to it.ms })
  }

  @Test fun `nothing comes a minute late, however much there is`() {
    val from = phone.now
    for (i in 1..30) phone.warning("w$i")
    phone.go(300_000)
    assertTrue(phone.heard.size in 5..7)
    assertTrue(phone.heard.last().at - from <= 20_000)
    assertEquals(phone.keys().distinct(), phone.keys())
  }

  @Test fun `many critical ones are each heard at least once`() {
    val all = (1..8).map { "c$it" }
    all.forEach { phone.critical(it) }
    phone.go(300_000)
    assertEquals(all.toSet(), phone.keys().toSet())
    for (key in all) phone.heard.filter { it.key == key }.let { h -> assertTrue(key, h.last().run { at + ms } - h[0].at <= 20_000) }
  }

  @Test fun `during a call or a voice note nothing sounds, and afterwards what is still critical`() {
    phone.critical("lidar_lost")
    phone.warning("hot")
    phone.go(1_000)
    phone.blocked = true
    phone.go(90_000)
    assertEquals(listOf(1_000L), phone.heard.map { it.ms })
    phone.blocked = false
    val from = phone.now
    phone.go(60_000)
    assertEquals(setOf("lidar_lost"), phone.keys().toSet()) // the warning is old by now
    assertTrue(phone.heard.size > 2)
    assertTrue(phone.heard.last().run { at + ms } - from <= 20_000) // with the second before, still 20 s in all
    assertTrue(phone.heard.sumOf { it.ms } <= 20_000)
  }

  @Test fun `interrupted again and again it does not get more than its time`() {
    phone.critical("lidar_lost")
    for (i in 1..40) {
      phone.blocked = false
      phone.go(3_000)
      phone.blocked = true
      phone.go(3_000)
    }
    assertTrue("${phone.heard.sumOf { it.ms }}", phone.heard.sumOf { it.ms } <= 20_000)
  }

  @Test fun `a silent one is never heard, and does not hold up others`() {
    phone.silent += "lidar_lost"
    phone.critical("lidar_lost")
    phone.warning("hot")
    phone.go(60_000)
    assertEquals(listOf("hot"), phone.keys())
    assertFalse(phone.policy.isInsisting)
    assertEquals(null, phone.policy.look(phone.now, false).againMs)
  }

  @Test fun `the voice switched off meanwhile holds for the next time already`() {
    phone.critical("lidar_lost")
    phone.go(1_000)
    phone.voice = false
    phone.go(60_000)
    assertEquals(2, phone.heard[0].parts.size)
    assertTrue(phone.heard.drop(1).isNotEmpty() && phone.heard.drop(1).all { it.parts == listOf<Part>(Part.BuiltIn("horn")) })
  }

  @Test fun `also on silent, switched off, ends the repeating`() {
    phone.critical("lidar_lost")
    phone.go(1_000)
    phone.onSilent = false
    phone.go(60_000)
    assertEquals(1, phone.heard.size)
  }

  @Test fun `a loose plug does not sound without end, and every time it is said within 20 seconds`() {
    val from = phone.now
    for (i in 1..100) { // 5 minutes: 2 s gone, 1 s there
      phone.critical("lidar_lost")
      phone.go(2_000)
      phone.policy.end("lidar_lost", phone.now)
      phone.go(1_000)
    }
    val minutes = (phone.now - from) / 60_000.0
    assertTrue("${phone.heard.size} in $minutes min", phone.heard.size in 5..20)
    phone.critical("lidar_lost") // and now it stays away
    val away = phone.now
    phone.go(60_000)
    assertTrue(phone.heard.last().at - away <= 20_000 && phone.heard.last().at >= away - 4_000)
  }

  @Test fun `after a minute without it, it counts as new`() {
    phone.critical("lidar_lost")
    phone.go(30_000)
    phone.policy.end("lidar_lost", phone.now)
    phone.go(61_000)
    phone.heard.clear()
    phone.critical("lidar_lost")
    phone.go(60_000)
    assertTrue(phone.heard.size > 2)
  }

  @Test fun `back before it was said to the end it is not said twice at once`() {
    phone.critical("lidar_lost")
    phone.go(1_000)
    phone.policy.end("lidar_lost", phone.now)
    phone.go(1_000)
    phone.critical("lidar_lost")
    phone.go(2_500)
    assertEquals(1, phone.heard.size)
    phone.go(60_000)
    assertTrue(phone.heard.size > 1)
    assertTrue(phone.heard.last().run { at + ms } - phone.heard[0].at <= 20_000)
  }

  @Test fun `the same message while it is being said or waits is not told twice`() {
    phone.warning("way")
    phone.go(1_000)
    phone.warning("way")
    phone.go(60_000)
    assertEquals(1, phone.heard.size)
    phone.warning("way") // but one that is repeated later is
    phone.go(60_000)
    assertEquals(2, phone.heard.size)
  }

  @Test fun `a recording that begins although something is critical makes it loud, unless the user knows`() {
    phone.critical("storage_very_low", risk = false)
    phone.critical("lidar_hot", risk = false)
    phone.go(60_000)
    phone.policy.quiet("lidar_hot")
    phone.heard.clear()
    phone.policy.recording(true, phone.now)
    phone.go(60_000)
    assertEquals(setOf("storage_very_low"), phone.keys().toSet())
    assertTrue(phone.heard.size > 1 && phone.heard.all { it.loud })
    phone.heard.clear()
    phone.policy.recording(true, phone.now) // told with every status
    phone.go(60_000)
    assertEquals(0, phone.heard.size)
  }

  /** Android ends the app and starts it again. */
  private fun Phone.restart(boot: Int = 7): Phone = Phone(length).also {
    it.now = now + 3_000
    it.policy.restore(policy.state(7), boot)
  }

  @Test fun `after a restart of the service, a warning goes on where it was`() {
    phone.critical("lidar_lost")
    phone.go(6_000) // in the second time
    val after = phone.restart()
    after.critical("lidar_lost", began = phone.now - 6_000)
    after.go(60_000)
    val all = phone.heard.sumOf { it.ms } + after.heard.sumOf { it.ms }
    assertTrue(after.heard.isNotEmpty())
    assertTrue("$all", all <= 20_000)
  }

  @Test fun `after a restart, what was tapped or told stays quiet`() {
    phone.critical("lidar_lost")
    phone.warning("hot")
    phone.go(9_000)
    phone.policy.quiet("lidar_lost")
    phone.go(1_000)
    val began = phone.now - 10_000
    val after = phone.restart()
    after.critical("lidar_lost", began = began)
    after.policy.announce("hot", "hot", false, false, after.now, began)
    after.go(60_000)
    assertEquals(emptyList<String>(), after.keys())
  }

  @Test fun `after a restart, what began meanwhile, got worse or concerns a new recording is told`() {
    phone.critical("lidar_lost")
    phone.warning("lidar_hot")
    phone.critical("storage_very_low", risk = false)
    phone.go(60_000)
    val began = phone.now - 60_000
    val after = phone.restart()
    after.now += 30_000
    after.critical("lidar_lost", began = after.now - 10_000)
    after.critical("lidar_hot", began = began)
    after.critical("storage_very_low", began = began)
    after.go(60_000)
    assertEquals(setOf("lidar_lost", "lidar_hot", "storage_very_low"), after.keys().toSet())
  }

  @Test fun `after the phone was switched off and on, an alert is new, however long that was ago`() {
    phone.critical("lidar_lost")
    phone.go(3_000)
    phone.policy.quiet()
    phone.go(3_000)
    val after = phone.restart(boot = 8)
    after.now += 3_600_000 // on for longer than before
    after.critical("lidar_lost", began = phone.now - 6_000)
    after.go(60_000)
    assertTrue(after.heard.size > 1)
  }

  @Test fun `a damaged state changes nothing`() {
    phone.critical("lidar_lost")
    phone.go(30_000)
    for (text in listOf(null, "", "{", "[]", "{\"lidar_lost\": 3}", "{\"boot\": 7}", "{\"boot\": 7, \"warnings\": {\"lidar_lost\": {\"at\": \"x\"}}}")) {
      val after = Phone()
      after.policy.restore(text, 7)
      after.critical("lidar_lost")
      after.go(60_000)
      assertTrue("$text", after.heard.size > 1)
    }
  }

  @Test fun `another scanner ends everything`() {
    phone.critical("lidar_lost")
    phone.go(1_000)
    phone.policy.clear()
    phone.go(60_000)
    assertEquals(listOf(1_000L), phone.heard.map { it.ms })
  }
}
