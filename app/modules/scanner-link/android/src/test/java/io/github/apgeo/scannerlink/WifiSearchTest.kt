package io.github.apgeo.scannerlink

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class WifiSearchTest {
  /** Networks are texts: "home" has no scanner, "A" and "B" have one each. */
  private class Pretended : Phone<String> {
    override var now = 0L
    override var wifiOn = true
    var here = listOf<String>()
    var joined: String? = null // through Android's window
    var asked = mutableListOf<Long>()
    override fun wifis() = here
    override fun isAlive(network: String) = network in here || network == joined
    override fun answers(network: String) = network != "home"
    var vpn = false
    override fun isForbidden() = vpn
    override fun ask() { asked += now }
  }

  private val phone = Pretended()
  private val search = WifiSearch(phone)
  private var current: String? = null

  /** Looks every 5 s, as the service does at its slowest. */
  private fun pass(seconds: Int, recording: Boolean = false) {
    val end = phone.now + seconds * 1000
    while (true) {
      current = search.find(current ?: phone.joined, recording)
      if (phone.now >= end) return
      phone.now += 5000
    }
  }

  @Test fun `the scanner's WiFi the phone is in is used without asking`() {
    phone.here = listOf("home", "A")
    pass(0)
    assertEquals("A", current)
    assertTrue(phone.asked.isEmpty())
  }

  @Test fun `Android is asked at once, and once only while nothing is recorded`() {
    phone.here = listOf("home")
    pass(3600)
    assertNull(current)
    assertEquals(listOf(0L), phone.asked)
    search.askNow()
    pass(0)
    assertEquals(2, phone.asked.size)
  }

  @Test fun `WiFi switched on later - the phone gets time to join by itself, then Android is asked`() {
    phone.wifiOn = false
    pass(60)
    assertTrue(search.isOff && phone.asked.isEmpty())
    phone.wifiOn = true
    pass(5)
    assertTrue(!search.isOff && phone.asked.isEmpty())
    pass(10)
    assertEquals(1, phone.asked.size)
  }

  @Test fun `a WiFi joined through Android's window and lost is asked for again, in a recording again and again`() {
    pass(0)
    phone.joined = "A"
    pass(20, true)
    assertEquals("A", current)
    phone.joined = null
    pass(10, true)
    assertEquals(1, phone.asked.size)
    pass(10, true)
    assertEquals(2, phone.asked.size)
    pass(1200, true)
    assertEquals(6, phone.asked.size)
    phone.joined = "A"
    pass(0, true)
    assertEquals("A", current)
  }

  @Test fun `a WiFi that the phone knows comes back by itself, and Android is asked only if it does not`() {
    phone.here = listOf("A")
    pass(0)
    search.connected("A")
    phone.here = emptyList()
    pass(40, true)
    phone.here = listOf("A")
    pass(5, true)
    assertEquals("A", current)
    assertTrue(phone.asked.isEmpty())
    phone.here = listOf("home")
    pass(70, true)
    assertNull(current)
    assertEquals(1, phone.asked.size)
  }

  @Test fun `a WiFi that had to be joined through Android's window is not waited for as a known one`() {
    phone.here = listOf("A")
    pass(0)
    search.connected("A")
    phone.here = emptyList() // the phone has forgotten it
    pass(65)
    assertEquals(1, phone.asked.size)
    phone.here = listOf("A2") // seen here before Android tells
    pass(0)
    search.joined("A2")
    search.connected("A2")
    assertFalse(search.isOther("A2"))
    phone.wifiOn = false
    phone.here = emptyList()
    pass(20)
    phone.wifiOn = true
    pass(15)
    assertEquals(2, phone.asked.size)
  }

  @Test fun `another scanner with the same address is left, also after the right one was there`() {
    phone.here = listOf("B")
    pass(0)
    search.connected("B")
    assertFalse(search.isOther("B")) // its code has changed now: say so
    phone.here = listOf("A")
    pass(0)
    assertEquals("A", current)
    assertTrue(search.isOther("A"))
    current = null
    pass(0)
    assertNull(current)
    assertTrue(search.isElsewhere)
    assertEquals(1, phone.asked.size)
    phone.here = listOf("A", "B")
    pass(5)
    assertEquals("B", current)
  }

  @Test fun `a refusal in the WiFi that was joined by its name is not another scanner`() {
    pass(0)
    phone.joined = "A"
    pass(0)
    assertFalse(search.isOther("A"))
    assertFalse(search.isOther(null))
  }

  @Test fun `with a VPN in the way Android is not asked, until it is gone`() {
    phone.here = listOf("home")
    phone.vpn = true
    pass(600)
    assertTrue(search.isBlocked && phone.asked.isEmpty())
    phone.vpn = false
    pass(0)
    assertFalse(search.isBlocked)
    assertEquals(1, phone.asked.size)
  }

  @Test fun `with a VPN the scanner's WiFi the phone is in is used, and a joined one is kept`() {
    phone.here = listOf("A")
    phone.vpn = true
    pass(0)
    assertEquals("A", current)
    assertFalse(search.isBlocked)
    phone.here = emptyList()
    phone.vpn = false
    pass(65)
    phone.joined = "B"
    search.joined("B")
    phone.vpn = true
    pass(600, true)
    assertEquals("B", current)
    assertEquals(1, phone.asked.size)
  }

  @Test fun `a lost known WiFi is waited for before a VPN is blamed`() {
    phone.here = listOf("A")
    phone.vpn = true
    pass(0)
    phone.here = emptyList()
    pass(40, true)
    assertFalse(search.isBlocked)
    pass(30, true)
    assertTrue(search.isBlocked)
  }

  @Test fun `the way to an address is known without sending anything`() {
    val here = java.net.InetAddress.getByName("127.0.0.1")
    assertTrue(Link.leadsThrough(java.net.URL("http://127.0.0.1:9/"), listOf(here)))
    assertFalse(Link.leadsThrough(java.net.URL("http://127.0.0.1:9/"), listOf(java.net.InetAddress.getByName("10.0.0.1"))))
    assertFalse(Link.leadsThrough(java.net.URL("http://127.0.0.1:9/"), emptyList()))
  }

  @Test fun `a dead network is not used any more`() {
    current = "gone"
    pass(0)
    assertNull(current)
    assertEquals(1, phone.asked.size)
  }
}
