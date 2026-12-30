package io.github.apgeo.scannerlink

/** What [WifiSearch] needs from the phone. N: a network. */
internal interface Phone<N> {
  val now: Long
  val wifiOn: Boolean
  /** The WiFi networks this phone is in. */
  fun wifis(): List<N>
  fun isAlive(network: N): Boolean
  /** Whether a scanner is there. */
  fun answers(network: N): Boolean
  /** Ask Android to join the scanner's WiFi. It opens a window for that, except perhaps when it was allowed before. */
  fun ask()
}

/**
 * Finds the scanner's WiFi: the one this phone is already in, or else the one that Android is asked to join. Has no Android parts, so it can
 * be checked on a PC. Used by the thread of the link; only [askNow], [joined] and [isElsewhere] also by others.
 */
internal class WifiSearch<N : Any>(private val phone: Phone<N>) {
  private val others = mutableSetOf<N>() // a scanner answers there, but refuses the access code
  private var last: N? = null // in use until now
  private var used: N? = null // the same, if the phone was in it already
  private var proven: N? = null // this scanner has sent its status there
  private var askAt: Long? = 0
  @Volatile private var joined: N? = null // through Android; can be found here a moment before Android tells
  @Volatile private var wish = false
  private var left = false // because of a VPN

  /** The WiFi of this phone is switched off. */
  var isOff = false
    private set

  /** The phone is in the WiFi of a scanner that refuses the access code: another one, or the code has changed. */
  @Volatile var isElsewhere = false
    private set

  fun askNow() { wish = true }

  /** Android has joined this one for the app. */
  fun joined(network: N) { joined = network }

  private fun isKnown(network: N?) = network != null && network == used && network != joined

  /**
   * @param current the network in use
   * @param recording as far as known: then it is worth asking again and again
   * @return the network to use now. If null, call again a little later
   */
  fun find(current: N?, recording: Boolean): N? {
    if (current != null && phone.isAlive(current)) {
      last = current
      return current
    }
    if (last != null) {
      // The phone comes back by itself to a WiFi that it knows, but not to one that it joined for this app.
      askAt = phone.now + if (isKnown(last)) KNOWN_MS else JOINED_MS
      if (!isKnown(last)) proven = null // it had to be asked, so it no longer knows the one of before
      last = null
      used = null
    }
    isOff = !phone.wifiOn
    if (isOff) {
      askAt = phone.now + if (proven != null) KNOWN_MS else SWITCHED_ON_MS
      return null
    }
    others.retainAll { phone.isAlive(it) }
    isElsewhere = others.isNotEmpty()
    phone.wifis().firstOrNull { it !in others && phone.answers(it) }?.let {
      last = it
      used = it
      return it
    }
    val now = phone.now
    if (wish || askAt?.let { now >= it } == true) {
      wish = false
      askAt = if (recording) now + AGAIN_MS else null
      phone.ask()
    }
    return null
  }

  /** The scanner has sent its status through this network. */
  fun connected(network: N?) {
    left = false
    if (isKnown(network)) proven = network
  }

  /**
   * A VPN on this phone keeps this app out of this network. A WiFi that Android joined only for the app cannot be reached in another way,
   * but one that the phone knows and joins by itself perhaps can.
   * @return whether to leave it, to give the phone that chance; only once, because Android may open its window again afterwards
   */
  fun isBlocked(network: N): Boolean {
    if (isKnown(network) || left) return false
    left = true
    last = null
    used = null
    askAt = phone.now + JOINED_MS
    return true
  }

  /** The access code was refused in this network. @return whether to go on, because the phone only happened to be in it */
  fun isOther(network: N?): Boolean {
    if (network == null || !isKnown(network) || network == proven) return false
    others += network
    isElsewhere = true
    last = null
    used = null
    askAt = phone.now
    return true
  }

  private companion object {
    const val SWITCHED_ON_MS = 8_000L // the phone may join a WiFi that it knows
    const val JOINED_MS = 15_000L
    const val KNOWN_MS = 60_000L
    const val AGAIN_MS = 300_000L
  }
}
