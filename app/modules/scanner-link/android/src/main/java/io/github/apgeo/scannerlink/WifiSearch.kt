package io.github.apgeo.scannerlink

import android.content.Context
import android.net.ConnectivityManager
import android.net.Network
import android.net.NetworkCapabilities
import android.net.wifi.WifiManager
import android.os.Build
import android.os.SystemClock
import java.io.IOException
import java.net.HttpURLConnection
import java.net.URL

/**
 * Finds the scanner's WiFi: the one this phone is already in, or else the one that Android is asked to join.
 * Android opens a window for that, so it is asked only once. Used by the thread of the link only.
 */
internal class WifiSearch(context: Context, private val target: Target, private val ask: () -> Unit) {
  private val networks = context.getSystemService(ConnectivityManager::class.java)
  private val wifi = context.applicationContext.getSystemService(Context.WIFI_SERVICE) as WifiManager
  private val others = mutableSetOf<Network>() // another scanner answers there
  private var used: Network? = null // the phone was in it already
  private var right = false
  private var asked = false
  private var askAt = 0L

  /** @return whether the scanner can be asked now. Otherwise call again a little later. */
  fun found(): Boolean {
    if (used != null && Link.network == used && networks.getNetworkCapabilities(used) == null) Link.network = null
    if (Link.network != null) return true
    used = null
    if (!wifi.isWifiEnabled) {
      Link.setState("wifi_off")
      asked = right
      askAt = SystemClock.elapsedRealtime() + BY_ITSELF_MS
      return false
    }
    if (Link.state == "wifi_off") Link.setState("waiting_wifi")
    @Suppress("DEPRECATION")
    for (network in networks.allNetworks) {
      val can = networks.getNetworkCapabilities(network) ?: continue
      if (network in others || !can.hasTransport(NetworkCapabilities.TRANSPORT_WIFI) || !can.hasCapability(NetworkCapabilities.NET_CAPABILITY_NOT_VPN)) continue
      if (!answers(network)) continue
      used = network
      Link.network = network
      return true
    }
    if (!asked && Build.VERSION.SDK_INT >= 29 && SystemClock.elapsedRealtime() >= askAt) {
      asked = true
      ask()
    }
    return false
  }

  /** The scanner has sent its status. If this phone leaves its WiFi now, it comes back by itself and Android need not be asked. */
  fun connected() {
    if (used == null) return
    right = true
    asked = true
  }

  /** The access code was refused. @return whether that was only another scanner, in whose WiFi the phone happened to be */
  fun isOther(): Boolean {
    val network = used ?: return false
    if (right) return false
    others += network
    used = null
    Link.network = null
    return true
  }

  /** Whether a scanner is there. Asked without the access code: any WiFi may be the current one. */
  private fun answers(network: Network): Boolean = try {
    val c = network.openConnection(URL(target.url + "/v1/info")) as HttpURLConnection
    try {
      c.connectTimeout = ANSWER_MS
      c.readTimeout = ANSWER_MS
      c.instanceFollowRedirects = false
      c.responseCode == 401 && c.contentType.orEmpty().startsWith("application/json")
    } finally {
      c.disconnect()
    }
  } catch (e: IOException) {
    false
  }

  private companion object {
    const val ANSWER_MS = 1500
    const val BY_ITSELF_MS = 8000L // after WiFi was switched on, the phone may join a network it knows
  }
}
