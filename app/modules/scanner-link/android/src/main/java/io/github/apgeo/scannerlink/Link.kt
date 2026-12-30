package io.github.apgeo.scannerlink

import android.net.Network
import android.os.SystemClock
import android.system.ErrnoException
import android.system.OsConstants
import org.json.JSONObject
import java.io.File
import java.io.IOException
import java.net.DatagramSocket
import java.net.HttpURLConnection
import java.net.InetAddress
import java.net.InetSocketAddress
import java.net.Proxy
import java.net.Socket
import java.net.URL

/** Where the scanner is and how to reach it. */
data class Target(val url: String, val token: String, val ssid: String?, val password: String?, val linkLostAfterMs: Long) {
  companion object {
    fun parse(json: String): Target {
      val o = JSONObject(json)
      fun text(name: String) = if (o.isNull(name)) null else o.getString(name).ifEmpty { null }
      return Target(o.getString("url").trimEnd('/'), o.getString("token"), text("ssid"), text("password"),
        o.optLong("linkLostAfterS", 60) * 1000)
    }
  }

  /** The same scanner, whatever the phone does when it is lost. */
  fun isSame(other: Target?) = other != null && other.copy(linkLostAfterMs = linkLostAfterMs) == this
}

/** What service and screens share. The service writes, the module reads and passes changes to JavaScript. */
object Link {
  /** connecting | waiting_wifi | wifi_off | wifi_refused | vpn | online | lost | unauthorized | off */
  @Volatile var state = "off"
    private set

  @Volatile var status: String? = null
    private set

  /** How long ago the status arrived. */
  val statusAgeMs get() = SystemClock.elapsedRealtime() - statusAt
  @Volatile private var statusAt = 0L

  @Volatile var network: Network? = null

  /** The addresses of this phone in [network]. */
  @Volatile var addresses: List<InetAddress> = emptyList()

  @Volatile var target: Target? = null

  @Volatile var listener: ((event: String, value: String) -> Unit)? = null

  /** Nothing may be asked from, or told about, the scanner before once another one is chosen. The service starts a moment later. */
  fun leave(next: Target) {
    if (target == null || next.isSame(target)) return
    target = null
    setStatus(null)
    setState("connecting")
  }

  fun setState(value: String) {
    if (state == value) return
    state = value
    listener?.invoke("onLink", value)
  }

  fun setStatus(value: String?) {
    statusAt = SystemClock.elapsedRealtime()
    status = value
    if (value != null) listener?.invoke("onStatus", value)
  }

  /** Whether a VPN on this phone forbids this app to choose the network. Android tells at once, nothing is sent. */
  fun isForbidden(network: Network): Boolean = try {
    Socket().use { network.bindSocket(it) }
    false
  } catch (e: IOException) {
    (e.cause as? ErrnoException)?.errno == OsConstants.EPERM // a network that is gone gives another one
  }

  /** Whether the way that Android chooses to this address begins at one of these addresses of the phone. Nothing is sent. */
  fun leadsThrough(url: URL, addresses: List<InetAddress>): Boolean = try {
    DatagramSocket().use {
      it.connect(InetSocketAddress(url.host, if (url.port > 0) url.port else url.defaultPort))
      it.localAddress in addresses
    }
  } catch (e: Exception) { // there is no way at all
    false
  }

  /** Through this network, also if a VPN forbids to choose it but Android's own way is the same. Never on another way: the access code is sent along. */
  fun through(network: Network, addresses: List<InetAddress>, url: URL): HttpURLConnection {
    if (!isForbidden(network)) return network.openConnection(url) as HttpURLConnection
    if (!leadsThrough(url, addresses)) throw IOException("A VPN on this phone blocks the way to the scanner")
    return url.openConnection(Proxy.NO_PROXY) as HttpURLConnection
  }

  fun open(target: Target, method: String, path: String, readTimeoutMs: Int): HttpURLConnection {
    val url = URL(target.url + path)
    // Bound to the scanner's WiFi. Otherwise Android would send this over mobile data, as that WiFi has no internet.
    val network = network
    if (target.ssid != null && network == null) throw IOException("Not connected to the scanner's WiFi")
    val c = if (network != null) through(network, addresses, url) else url.openConnection() as HttpURLConnection
    c.requestMethod = method
    c.connectTimeout = 5000
    c.readTimeout = readTimeoutMs
    c.useCaches = false
    c.setRequestProperty("X-Mandeye-Token", target.token)
    return c
  }

  /** @return HTTP code and body */
  fun request(method: String, path: String, body: String?): Pair<Int, String> {
    val target = target ?: throw IOException("Not connected")
    val c = open(target, method, path, 20000)
    try {
      if (method != "GET") {
        val bytes = (body ?: "{}").toByteArray()
        c.doOutput = true
        c.setFixedLengthStreamingMode(bytes.size) // also keeps Android from repeating a command by itself
        c.setRequestProperty("Content-Type", "application/json")
        c.outputStream.use { it.write(bytes) }
      }
      return answer(c)
    } finally {
      c.disconnect()
    }
  }

  private fun answer(c: HttpURLConnection): Pair<Int, String> {
    val code = c.responseCode
    val stream = if (code < 400) c.inputStream else c.errorStream
    return code to (stream?.bufferedReader()?.use { it.readText() } ?: "")
  }

  /** Sends a whole file. @return HTTP code and body */
  fun send(path: String, file: File): Pair<Int, String> {
    val target = target ?: throw IOException("Not connected")
    val c = open(target, "PUT", path, 60000)
    try {
      c.doOutput = true
      c.setFixedLengthStreamingMode(file.length())
      c.setRequestProperty("Content-Type", "application/octet-stream")
      try {
        c.outputStream.use { out -> file.inputStream().use { it.copyTo(out, 64 * 1024) } }
      } catch (e: IOException) { // perhaps the scanner refused it before it had everything, then it said why
        return try { answer(c) } catch (_: IOException) { throw e }
      }
      return answer(c)
    } finally {
      c.disconnect()
    }
  }
}
