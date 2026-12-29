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
import java.net.HttpURLConnection

/**
 * Keeps the connection to the scanner while the app is in the background or the phone is locked, and raises the
 * notifications. The screens only show what this service has received.
 */
class LinkService : Service() {
  private var worker: Thread? = null
  private var wifi: ConnectivityManager.NetworkCallback? = null
  @Volatile private var connection: HttpURLConnection? = null
  private lateinit var wake: PowerManager.WakeLock
  private lateinit var radio: WifiManager.WifiLock
  private lateinit var policy: AlertPolicy
  private var lastSummary = ""
  private val main = Handler(Looper.getMainLooper())

  override fun onBind(intent: Intent?): IBinder? = null

  override fun onCreate() {
    super.onCreate()
    val manager = getSystemService(NotificationManager::class.java)
    if (Build.VERSION.SDK_INT >= 26) {
      manager.createNotificationChannel(NotificationChannel(ONGOING, "Connection", NotificationManager.IMPORTANCE_LOW))
      manager.createNotificationChannel(NotificationChannel(WARNING, "Warnings", NotificationManager.IMPORTANCE_DEFAULT))
      manager.createNotificationChannel(
        NotificationChannel(CRITICAL, "Recording at risk", NotificationManager.IMPORTANCE_HIGH).apply {
          enableVibration(true)
          vibrationPattern = longArrayOf(0, 500, 200, 500, 200, 500)
          lockscreenVisibility = Notification.VISIBILITY_PUBLIC
        })
    }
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
    val target = try {
      Target.parse(json!!)
    } catch (e: Exception) {
      stopSelf()
      return START_NOT_STICKY
    }
    // Chosen again after Android had not joined the WiFi: ask once more.
    if (target != Link.target || worker == null || Link.state == "wifi_refused") {
      disconnect()
      connect(target)
    }
    return START_STICKY
  }

  private fun connect(target: Target) {
    policy = AlertPolicy(target.linkLostAfterMs)
    Link.target = target
    Odometry.onTarget(target)
    Link.setStatus(null)
    Link.setState(if (target.ssid != null) "waiting_wifi" else "connecting")
    worker = Thread({ run(target) }, "scanner-link").also { it.start() }
  }

  private fun disconnect() {
    val old = worker
    worker = null
    old?.interrupt()
    connection?.disconnect()
    leaveWifi()
    Link.network = null
    Link.target = null
  }

  private fun leaveWifi() {
    wifi?.let { getSystemService(ConnectivityManager::class.java).unregisterNetworkCallback(it) }
    wifi = null
  }

  @RequiresApi(29)
  private fun joinWifi(target: Target) {
    leaveWifi()
    val specifier = WifiNetworkSpecifier.Builder().setSsid(target.ssid!!).apply {
      target.password?.let { setWpa2Passphrase(it) }
    }.build()
    val request = NetworkRequest.Builder()
      .addTransportType(NetworkCapabilities.TRANSPORT_WIFI)
      .removeCapability(NetworkCapabilities.NET_CAPABILITY_INTERNET)
      .setNetworkSpecifier(specifier)
      .build()
    val callback = object : ConnectivityManager.NetworkCallback() {
      override fun onAvailable(network: Network) {
        Link.network = network
        worker?.interrupt() // do not wait for the next attempt
      }

      override fun onLost(network: Network) {
        if (Link.network == network) Link.network = null
        connection?.disconnect()
      }

      override fun onUnavailable() {
        if (Link.network == null) Link.setState("wifi_refused")
      }
    }
    wifi = callback
    getSystemService(ConnectivityManager::class.java).requestNetwork(request, callback, JOIN_MS)
  }

  private fun run(target: Target) {
    val me = Thread.currentThread()
    var pause = 1000L
    val search = target.ssid?.let {
      WifiSearch(this, target) { main.post { if (worker === me && Link.network == null && Build.VERSION.SDK_INT >= 29) joinWifi(target) } }
    }
    while (worker === me) {
      if (search == null || search.found()) {
        try {
          follow(target, me, search) { pause = 1000L; search?.connected() }
        } catch (e: Exception) {
          Log.i(TAG, "link: $e")
        }
        connection = null
      }
      if (worker !== me) return
      if (Link.state == "online") Link.setState("lost")
      if (Link.status != null) apply(policy.onLost(SystemClock.elapsedRealtime()))
      try {
        Thread.sleep(pause)
        pause = (pause * 2).coerceAtMost(if (Link.state == "unauthorized") 30000L else 5000L)
      } catch (e: InterruptedException) {
        pause = 1000L
      }
    }
  }

  private fun follow(target: Target, me: Thread, search: WifiSearch?, connected: () -> Unit) {
    // The gateway sends at least every 2 seconds, so 8 seconds of silence mean that the link is gone.
    val c = Link.open(target, "GET", "/v1/events", 8000)
    connection = c
    try {
      when (c.responseCode) {
        200 -> Unit
        401 -> {
          if (search?.isOther() != true) Link.setState("unauthorized")
          return
        }
        else -> return
      }
      EventReader(c.inputStream.bufferedReader()).forEach { kind, data ->
        if (worker !== me || Link.target != target) return@forEach
        if (kind == "status") {
          connected()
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

  private fun apply(notices: List<Notice>) {
    // Only during a recording is it worth the battery to stay awake.
    if (policy.isBusy) {
      if (!wake.isHeld) wake.acquire(12 * 3600 * 1000L)
      if (!radio.isHeld) radio.acquire()
    } else release()
    val manager = NotificationManagerCompat.from(this)
    if (Build.VERSION.SDK_INT >= 33 &&
      ContextCompat.checkSelfPermission(this, Manifest.permission.POST_NOTIFICATIONS) != PackageManager.PERMISSION_GRANTED) return
    for (notice in notices) when (notice) {
      is Notice.Remove -> manager.cancel(notice.key, ALERT_ID)
      is Notice.Show -> manager.notify(notice.key, ALERT_ID,
        NotificationCompat.Builder(this, if (notice.urgent) CRITICAL else WARNING)
          .setSmallIcon(R.drawable.scanner_link)
          .setContentTitle(notice.title)
          .setContentText(notice.text)
          .setStyle(NotificationCompat.BigTextStyle().bigText(notice.text))
          .setPriority(if (notice.urgent) NotificationCompat.PRIORITY_HIGH else NotificationCompat.PRIORITY_DEFAULT)
          .setCategory(if (notice.urgent) NotificationCompat.CATEGORY_ALARM else NotificationCompat.CATEGORY_STATUS)
          .setVisibility(NotificationCompat.VISIBILITY_PUBLIC)
          .setContentIntent(openApp())
          .build())
    }
    if (policy.summary != lastSummary) {
      lastSummary = policy.summary
      manager.notify(ONGOING_ID, ongoing(lastSummary))
    }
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
    const val PREFS = "scanner_link"
    private const val JOIN_MS = 90_000 // Android does not always tell that its window was closed
    private const val TAG = "ScannerLink"
    private const val ONGOING = "connection"
    private const val WARNING = "warnings"
    private const val CRITICAL = "critical"
    private const val ONGOING_ID = 1
    private const val ALERT_ID = 2
  }
}
