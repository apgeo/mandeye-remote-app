package io.github.apgeo.scannerlink

import android.Manifest
import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.app.Service
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.content.pm.ServiceInfo
import android.net.ConnectivityManager
import android.net.Network
import android.net.NetworkCapabilities
import android.net.NetworkRequest
import android.net.wifi.WifiManager
import android.net.wifi.WifiNetworkSpecifier
import android.os.Build
import android.os.Handler
import android.os.IBinder
import android.os.Looper
import android.os.PowerManager
import android.os.SystemClock
import android.util.Log
import androidx.annotation.RequiresApi
import androidx.core.app.NotificationCompat
import androidx.core.app.NotificationManagerCompat
import androidx.core.app.ServiceCompat
import androidx.core.content.ContextCompat
import org.json.JSONObject
import java.io.IOException
import java.net.HttpURLConnection
import java.net.URL

/**
 * Keeps the connection to the scanner while the app is in the background or the phone is locked, and raises the
 * notifications. The screens only show what this service has received.
 */
class LinkService : Service() {
  private val lock = Any() // for worker, wifi and Link.network: an old thread or callback must not change what the new one uses
  @Volatile private var worker: Thread? = null
  private var wifi: ConnectivityManager.NetworkCallback? = null
  @Volatile private var search: WifiSearch<Network>? = null
  @Volatile private var connection: HttpURLConnection? = null
  private lateinit var wake: PowerManager.WakeLock
  private lateinit var radio: WifiManager.WifiLock
  private lateinit var policy: AlertPolicy
  @Volatile private var lastSummary = ""
  private val main = Handler(Looper.getMainLooper())

  override fun onBind(intent: Intent?): IBinder? = null

  override fun onCreate() {
    super.onCreate()
    val manager = getSystemService(NotificationManager::class.java)
    if (Build.VERSION.SDK_INT >= 26) {
      manager.createNotificationChannel(NotificationChannel(ONGOING, "Connection", NotificationManager.IMPORTANCE_LOW))
    }
    Announcer.prepare(this)
    wake = getSystemService(PowerManager::class.java).newWakeLock(PowerManager.PARTIAL_WAKE_LOCK, "mandeye:link")
    wake.setReferenceCounted(false)
    @Suppress("DEPRECATION")
    val mode = if (Build.VERSION.SDK_INT >= 29) WifiManager.WIFI_MODE_FULL_LOW_LATENCY else WifiManager.WIFI_MODE_FULL_HIGH_PERF
    radio = (applicationContext.getSystemService(Context.WIFI_SERVICE) as WifiManager).createWifiLock(mode, "mandeye:link")
    radio.setReferenceCounted(false)
  }

  override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
    // After Android has ended the process, the intent is null and the stored target is used.
    val prefs = getSharedPreferences(PREFS, MODE_PRIVATE)
    val json = intent?.getStringExtra(TARGET)?.also { prefs.edit().putString(TARGET, it).apply() } ?: prefs.getString(TARGET, null)
    ServiceCompat.startForeground(this, ONGOING_ID, ongoing("Connecting"),
      if (Build.VERSION.SDK_INT >= 29) ServiceInfo.FOREGROUND_SERVICE_TYPE_CONNECTED_DEVICE else 0)
    lastSummary = "" // the notification has just been replaced
    val target = try {
      Target.parse(json!!)
    } catch (e: Exception) {
      stopSelf()
      return START_NOT_STICKY
    }
    if (worker == null || !target.isSame(Link.target)) {
      disconnect()
      connect(target, intent == null && prefs.getBoolean(BUSY, false), prefs.getBoolean(LOST_TOLD, false))
    } else {
      policy.linkLostAfterMs = target.linkLostAfterMs
      // "Try again", or chosen again after Android had not joined the WiFi. What is known about a recording stays.
      if (intent?.getBooleanExtra(AGAIN, false) == true || Link.state == "wifi_refused" || search?.isElsewhere == true) {
        search?.askNow()
        worker?.interrupt()
      }
    }
    return START_STICKY
  }

  /** @param busy a recording ran when Android ended the process. Perhaps nothing is heard of the scanner any more.  @param lostTold and that was announced */
  private fun connect(target: Target, busy: Boolean, lostTold: Boolean) {
    policy = AlertPolicy(target.linkLostAfterMs, busy, lostTold)
    storeBusy()
    Link.target = target
    Odometry.onTarget(target)
    Link.setStatus(null)
    Link.setState(if (target.ssid != null) "waiting_wifi" else "connecting")
    synchronized(lock) { worker = Thread({ run(target) }, "scanner-link") }
    worker?.start()
  }

  private fun disconnect() {
    val old = worker
    synchronized(lock) {
      worker = null
      leaveWifi()
      Link.network = null
    }
    search = null
    old?.interrupt()
    if (old != null) Announcer.clear()
    connection?.disconnect()
    Link.target = null
  }

  private fun leaveWifi() {
    wifi?.let { getSystemService(ConnectivityManager::class.java).unregisterNetworkCallback(it) }
    wifi = null
  }

  @RequiresApi(29)
  private fun joinWifi(target: Target) {
    leaveWifi()
    Link.setState("waiting_wifi")
    val specifier = try {
      WifiNetworkSpecifier.Builder().setSsid(target.ssid!!).apply { target.password?.let { setWpa2Passphrase(it) } }.build()
    } catch (e: IllegalArgumentException) { // no WiFi has such a name or password
      return Link.setState("wifi_refused")
    }
    val request = NetworkRequest.Builder()
      .addTransportType(NetworkCapabilities.TRANSPORT_WIFI)
      .removeCapability(NetworkCapabilities.NET_CAPABILITY_INTERNET)
      .setNetworkSpecifier(specifier)
      .build()
    val callback = object : ConnectivityManager.NetworkCallback() {
      override fun onAvailable(network: Network) {
        synchronized(lock) {
          if (wifi !== this) return
          search?.joined(network)
          Link.network = network
          worker?.interrupt() // do not wait for the next attempt
        }
      }

      override fun onLost(network: Network) {
        synchronized(lock) {
          if (wifi !== this || Link.network != network) return
          Link.network = null
        }
        connection?.disconnect()
      }

      override fun onUnavailable() {
        synchronized(lock) {
          if (wifi === this && Link.network == null) Link.setState(if (search?.isElsewhere == true) "unauthorized" else "wifi_refused")
        }
      }
    }
    wifi = callback
    getSystemService(ConnectivityManager::class.java).requestNetwork(request, callback, JOIN_MS)
  }

  /** The phone's side of the search, for the thread [me]. */
  private inner class ThisPhone(private val target: Target, private val me: Thread) : Phone<Network> {
    private val networks = getSystemService(ConnectivityManager::class.java)
    private val wifi = applicationContext.getSystemService(Context.WIFI_SERVICE) as WifiManager
    override val now get() = SystemClock.elapsedRealtime()
    override val wifiOn get() = wifi.isWifiEnabled
    override fun isAlive(network: Network) = networks.getNetworkCapabilities(network) != null

    @Suppress("DEPRECATION")
    override fun wifis() = networks.allNetworks.filter {
      val can = networks.getNetworkCapabilities(it)
      can != null && can.hasTransport(NetworkCapabilities.TRANSPORT_WIFI) && can.hasCapability(NetworkCapabilities.NET_CAPABILITY_NOT_VPN)
    }

    /** Asked without the access code: any WiFi may be the current one. */
    override fun answers(network: Network): Boolean = try {
      val c = Link.through(network, addresses(network), URL(target.url + "/v1/info"))
      try {
        c.connectTimeout = ANSWER_MS
        c.readTimeout = ANSWER_MS
        c.instanceFollowRedirects = false
        c.responseCode == 401 && c.contentType.orEmpty().startsWith("application/json")
      } finally {
        c.disconnect()
      }
    } catch (e: Exception) {
      Log.i(TAG, "no scanner found in this WiFi: $e")
      false
    }

    fun addresses(network: Network) = networks.getLinkProperties(network)?.linkAddresses?.map { it.address } ?: emptyList()

    @Suppress("DEPRECATION")
    override fun isForbidden() = networks.allNetworks.any {
      networks.getNetworkCapabilities(it)?.hasCapability(NetworkCapabilities.NET_CAPABILITY_NOT_VPN) == true && Link.isForbidden(it)
    }

    override fun ask() {
      main.post {
        synchronized(lock) {
          if (worker !== me || Link.network != null) return@post
          if (Build.VERSION.SDK_INT >= 29) joinWifi(target)
          else Link.setState(if (search?.isElsewhere == true) "unauthorized" else "wifi_refused") // the user has to join it in the settings
        }
      }
    }
  }

  private fun run(target: Target) {
    val me = Thread.currentThread()
    var pause = 1000L
    var heard = SystemClock.elapsedRealtime()
    val phone = ThisPhone(target, me)
    val search = target.ssid?.let { WifiSearch(phone) }
    synchronized(lock) { if (worker === me) this.search = search }
    while (worker === me) {
      try {
        if (search == null || (find(search, me) && isOpen(target, phone, me))) follow(target, me, search) {
          pause = 1000L
          heard = SystemClock.elapsedRealtime()
        }
      } catch (e: Exception) {
        Log.i(TAG, "link: $e")
      }
      connection = null
      if (worker !== me) return
      if (Link.state == "online") Link.setState("lost")
      if (Link.status != null || policy.isBusy) apply(policy.onLost(SystemClock.elapsedRealtime()))
      else summarize(if (Link.state == "vpn") "Blocked by a VPN on this phone" else "Connecting")
      try {
        Thread.sleep(pause)
        val most = if (Link.state == "unauthorized") 30_000L else if (SystemClock.elapsedRealtime() - heard > 600_000) 15_000L else 5000L
        pause = (pause * 2).coerceAtMost(most)
      } catch (e: InterruptedException) {
        pause = 1000L
      }
    }
  }

  /** @return whether the phone is in the scanner's WiFi */
  private fun find(search: WifiSearch<Network>, me: Thread): Boolean {
    val current = Link.network
    val found = search.find(current, policy.isBusy)
    synchronized(lock) {
      if (worker !== me) return false
      if (Link.network == current) Link.network = found // otherwise Android has just joined it
      if (Link.network != null) return true
    }
    if (search.isOff) Link.setState("wifi_off")
    else if (search.isBlocked) Link.setState("vpn")
    else if (Link.state == "wifi_off" || Link.state == "vpn") Link.setState(if (Link.status != null) "lost" else "waiting_wifi")
    return false
  }

  /** @return whether the scanner can be asked in its WiFi: always, unless a VPN on this phone is in the way */
  private fun isOpen(target: Target, phone: ThisPhone, me: Thread): Boolean {
    val network = Link.network ?: return false
    val addresses = phone.addresses(network)
    val open = !Link.isForbidden(network) || Link.leadsThrough(URL(target.url), addresses)
    synchronized(lock) {
      if (worker !== me || Link.network != network) return false
      Link.addresses = addresses
      if (!open) Link.setState("vpn") else if (Link.state == "vpn") Link.setState(if (Link.status != null) "lost" else "connecting")
    }
    return open
  }

  private fun follow(target: Target, me: Thread, search: WifiSearch<Network>?, connected: () -> Unit) {
    val network = Link.network
    // The gateway sends at least every 2 seconds, so 8 seconds of silence mean that the link is gone.
    val c = Link.open(target, "GET", "/v1/events", 8000)
    connection = c
    try {
      when (c.responseCode) {
        200 -> Unit
        401 -> {
          if (search?.isOther(network) != true) return Link.setState("unauthorized")
          synchronized(lock) { if (worker === me && Link.network == network) Link.network = null }
          return
        }
        else -> return
      }
      EventReader(c.inputStream.bufferedReader()).forEach { kind, data ->
        if (worker !== me) throw IOException("another scanner was chosen")
        if (kind == "status") {
          connected()
          search?.connected(network)
          val status = JSONObject(data)
          val notices = policy.onStatus(status)
          Link.setStatus(data)
          Link.setState("online")
          apply(notices)
          Odometry.onStatus(this, status, policy.isBusy)
        }
      }
    } finally {
      c.disconnect()
    }
  }

  private fun storeBusy() {
    val prefs = getSharedPreferences(PREFS, MODE_PRIVATE)
    if (prefs.getBoolean(BUSY, false) != policy.isBusy || prefs.getBoolean(LOST_TOLD, false) != policy.isLostTold)
      prefs.edit().putBoolean(BUSY, policy.isBusy).putBoolean(LOST_TOLD, policy.isLostTold).apply()
  }

  private fun apply(notices: List<Notice>) {
    storeBusy()
    // Only during a recording is it worth the battery to stay awake.
    if (policy.isBusy) {
      if (!wake.isHeld) wake.acquire(12 * 3600 * 1000L)
      if (!radio.isHeld) radio.acquire()
    } else release()
    Announcer.recording(policy.isAtRisk)
    for (notice in notices) if (notice is Notice.Show) Announcer.alert(notice) else Announcer.over(notice.key)
    val manager = NotificationManagerCompat.from(this)
    if (Build.VERSION.SDK_INT >= 33 &&
      ContextCompat.checkSelfPermission(this, Manifest.permission.POST_NOTIFICATIONS) != PackageManager.PERMISSION_GRANTED) return
    for (notice in notices) when (notice) {
      is Notice.Remove -> manager.cancel(notice.key, ALERT_ID)
      is Notice.Show -> manager.notify(notice.key, ALERT_ID,
        NotificationCompat.Builder(this, if (notice.urgent) Announcer.CRITICAL else Announcer.WARNING)
          .setSmallIcon(R.drawable.scanner_link)
          .setContentTitle(notice.title)
          .setContentText(notice.text)
          .setStyle(NotificationCompat.BigTextStyle().bigText(notice.text))
          .setPriority(if (notice.urgent) NotificationCompat.PRIORITY_HIGH else NotificationCompat.PRIORITY_DEFAULT)
          .setCategory(if (notice.urgent) NotificationCompat.CATEGORY_ALARM else NotificationCompat.CATEGORY_STATUS)
          .setVisibility(NotificationCompat.VISIBILITY_PUBLIC)
          .setContentIntent(Announcer.tapIntent(this))
          .setDeleteIntent(Announcer.quietIntent(this, notice.key))
          .apply { if (notice.urgent) addAction(0, "Quiet", Announcer.quietIntent(this@LinkService, notice.key)) }
          .build())
    }
    summarize(policy.summary)
  }

  /** In the permanent notification. */
  private fun summarize(text: String) {
    if (text == lastSummary || (Build.VERSION.SDK_INT >= 33 &&
        ContextCompat.checkSelfPermission(this, Manifest.permission.POST_NOTIFICATIONS) != PackageManager.PERMISSION_GRANTED)) return
    lastSummary = text
    NotificationManagerCompat.from(this).notify(ONGOING_ID, ongoing(text))
  }

  private fun release() {
    if (wake.isHeld) wake.release()
    if (radio.isHeld) radio.release()
  }

  private fun openApp(): PendingIntent? = packageManager.getLaunchIntentForPackage(packageName)?.let {
    PendingIntent.getActivity(this, 0, it, PendingIntent.FLAG_IMMUTABLE)
  }

  private fun ongoing(text: String): Notification = NotificationCompat.Builder(this, ONGOING)
    .setSmallIcon(R.drawable.scanner_link)
    .setContentTitle("MANDEYE scanner")
    .setContentText(text)
    .setOngoing(true)
    .setOnlyAlertOnce(true)
    .setContentIntent(openApp())
    .build()

  override fun onDestroy() {
    disconnect()
    release()
    Odometry.onLeft()
    Link.setStatus(null)
    Link.setState("off")
    super.onDestroy()
  }

  companion object {
    const val TARGET = "target"
    const val AGAIN = "again"
    private const val BUSY = "busy"
    private const val LOST_TOLD = "lost_told"
    const val PREFS = "scanner_link"
    private const val ANSWER_MS = 1500
    private const val JOIN_MS = 90_000 // Android does not always tell that its window was closed
    private const val TAG = "ScannerLink"
    private const val ONGOING = "connection"
    private const val ONGOING_ID = 1
    private const val ALERT_ID = 2
  }
}
