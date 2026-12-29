package io.github.apgeo.scannerlink

import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.app.Service
import android.content.Context
import android.content.Intent
import android.content.IntentFilter
import android.content.pm.ServiceInfo
import android.os.BatteryManager
import android.os.Build
import android.os.Debug
import android.os.IBinder
import android.os.PowerManager
import android.os.SystemClock
import android.util.Log
import androidx.core.app.NotificationCompat
import androidx.core.app.ServiceCompat
import org.json.JSONArray
import org.json.JSONObject
import java.io.File

/** The speed trial. A service of its own, so that it goes on with the phone locked, as the real calculation has to. */
class TrialService : Service() {
  private lateinit var wake: PowerManager.WakeLock
  private lateinit var power: PowerManager
  private var worker: Thread? = null

  override fun onBind(intent: Intent?): IBinder? = null

  override fun onCreate() {
    super.onCreate()
    power = getSystemService(PowerManager::class.java)
    wake = power.newWakeLock(PowerManager.PARTIAL_WAKE_LOCK, "mandeye:trial").apply { setReferenceCounted(false) }
    if (Build.VERSION.SDK_INT >= 26) getSystemService(NotificationManager::class.java)
      .createNotificationChannel(NotificationChannel(CHANNEL, "Speed trial", NotificationManager.IMPORTANCE_LOW))
  }

  override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
    ServiceCompat.startForeground(this, ID, notification("Starting"),
      if (Build.VERSION.SDK_INT >= 34) ServiceInfo.FOREGROUND_SERVICE_TYPE_SPECIAL_USE else 0)
    if (worker == null) {
      val changes = intent?.getStringExtra(CHANGES) ?: "{}"
      wake.acquire(12 * 3600 * 1000L)
      worker = Thread({
        try {
          run(changes)
        } catch (e: Throwable) {
          Log.e(TAG, "report", e)
        } finally {
          progress = null
          ServiceCompat.stopForeground(this, ServiceCompat.STOP_FOREGROUND_REMOVE)
          stopSelf()
        }
      }, "speed-trial").also { it.start() }
    }
    return START_NOT_STICKY // a trial that was cut short is worth nothing
  }

  override fun onDestroy() {
    stopping = true
    stop?.invoke()
    if (wake.isHeld) wake.release()
    super.onDestroy()
  }

  private fun run(changes: String) {
    val report = JSONObject().put("phone", "${Build.MANUFACTURER} ${Build.MODEL}").put("android", Build.VERSION.RELEASE)
      .put("cores", Runtime.getRuntime().availableProcessors()).put("app", packageManager.getPackageInfo(packageName, 0).versionName)
      .put("charging", battery().first)
    var handle = 0L
    stopping = false
    say("Making the cave", 0f)
    try {
      val all = JSONObject(String(Native.settings(changes.toByteArray())))
      val trial = all.getJSONObject("trial")
      val minutes = trial.getDouble("minutes") * 60 // in s
      val slice = trial.getDouble("slice_s")
      val race = trial.getDouble("race_s")
      val paced = trial.getString("paced")
      handle = Native.trialCreate(changes.toByteArray())
      synchronized(lock) { stop = { Native.trialStop(handle) } }
      val threads = Runtime.getRuntime().availableProcessors().coerceIn(1, 8)
      val begin = SystemClock.elapsedRealtime()
      making("Making the cave", handle) { Native.trialPrepare(handle, threads) }
      report.put("prepareS", (SystemClock.elapsedRealtime() - begin) / 1000.0)
      val races = JSONArray()
      report.put("races", races)
      for ((i, preset) in PRESETS.withIndex()) {
        if (stopping || race <= 0) break
        say("Preset $preset without pauses", i / PRESETS.size.toFloat())
        races.put(JSONObject(String(Native.trialRace(handle, preset.toByteArray(), race))))
        keep(report)
      }
      val chamber = SystemClock.elapsedRealtime()
      if (!stopping && race > 0) {
        making("Preset $paced in a large chamber", handle) {
          val r = JSONObject(String(Native.trialChamber(handle, paced.toByteArray(), CHAMBER_S, threads)))
          if (!stopping) report.put("chamber", r)
        }
        keep(report)
      }
      val total = maxOf(minutes / 2, minutes - (SystemClock.elapsedRealtime() - chamber) / 1000.0) // so that the whole takes no longer
      val slices = JSONArray()
      report.put("paced", paced).put("slices", slices)
      var done = 0.0
      while (done < total && !stopping) {
        say("As in a recording: minute ${(done / 60).toInt()} of ${(total / 60).toInt()}", (done / total).toFloat())
        val r = JSONObject(String(Native.trialPace(handle, paced.toByteArray(), minOf(slice, total - done), maxOf(0, heat()))))
        if (stopping) break
        val (charging, level, warm) = battery()
        slices.put(r.put("heat", heat()).put("battery", level).put("batteryC", warm).put("memoryMb", Debug.getPss() / 1024.0)
          .put("charging", charging).put("screen", power.isInteractive).put("saver", power.isPowerSaveMode))
        report.put("total", JSONObject(String(Native.trialTotal(handle))))
        keep(report)
        done += slice
      }
      report.put("ended", if (stopping) "Stopped before the end" else "Finished")
    } catch (e: Throwable) { // also no memory: it must not end the app, which may be watching a recording
      Log.e(TAG, "failed", e)
      report.put("ended", "Failed: ${e.message}")
    } finally {
      synchronized(lock) {
        stop = null
        if (handle != 0L) Native.trialDestroy(handle)
      }
      keep(report)
      progress = null
      Link.listener?.invoke("onTrial", state(this))
    }
  }

  /** A full phone must not keep the trial from going on and from ending properly. */
  private fun keep(report: JSONObject) {
    try {
      val text = TrialReport.text(JSONObject(report.toString()))
      latest = text
      file(this).writeText(text)
    } catch (e: Exception) {
      Log.w(TAG, "report: $e")
    }
  }

  /** Does something that [Native.trialProgress] knows about, and shows how far it is. */
  private fun making(text: String, handle: Long, work: () -> Unit) {
    val watch = Thread {
      try {
        while (true) {
          say(text, Native.trialProgress(handle))
          Thread.sleep(500)
        }
      } catch (_: InterruptedException) {
        // made
      } catch (e: Exception) {
        Log.w(TAG, "progress: $e")
      }
    }.also { it.start() }
    try {
      work()
    } finally {
      watch.interrupt()
      watch.join()
    }
  }

  private fun heat() = if (Build.VERSION.SDK_INT >= 29) power.currentThermalStatus else -1

  /** charging, %, °C */
  private fun battery(): Triple<Boolean, Int, Double> {
    val b = registerReceiver(null, IntentFilter(Intent.ACTION_BATTERY_CHANGED)) ?: return Triple(false, 0, 0.0)
    val level = b.getIntExtra(BatteryManager.EXTRA_LEVEL, 0) * 100 / b.getIntExtra(BatteryManager.EXTRA_SCALE, 100).coerceAtLeast(1)
    return Triple(b.getIntExtra(BatteryManager.EXTRA_PLUGGED, 0) != 0, level, b.getIntExtra(BatteryManager.EXTRA_TEMPERATURE, 0) / 10.0)
  }

  private fun say(text: String, part: Float) {
    val new = progress?.first != text
    progress = text to part
    Link.listener?.invoke("onTrial", state(this))
    if (new) getSystemService(NotificationManager::class.java).notify(ID, notification(text))
  }

  private fun notification(text: String): Notification = NotificationCompat.Builder(this, CHANNEL)
    .setSmallIcon(R.drawable.scanner_link)
    .setContentTitle("Speed trial")
    .setContentText(text)
    .setOngoing(true)
    .setOnlyAlertOnce(true)
    .setContentIntent(packageManager.getLaunchIntentForPackage(packageName)?.let { PendingIntent.getActivity(this, 0, it, PendingIntent.FLAG_IMMUTABLE) })
    .build()

  companion object {
    const val CHANGES = "changes"
    private val PRESETS = listOf("precise", "balanced", "fast")
    private const val CHANNEL = "trial"
    private const val ID = 4
    private const val TAG = "SpeedTrial"
    private const val CHAMBER_S = 20.0 // of data
    @Volatile private var latest: String? = null // the report, also when it could not be written
    private val lock = Any()
    private var stop: (() -> Unit)? = null
    @Volatile private var stopping = false
    @Volatile private var progress: Pair<String, Float>? = null

    private fun file(c: Context) = File(c.filesDir, "speed-trial.txt")

    fun stop() {
      stopping = true
      synchronized(lock) { stop?.invoke() }
    }

    /** JSON: running, step, part from 0 to 1, report */
    fun state(c: Context): String {
      val p = progress
      val report = latest ?: try {
        file(c).takeIf { it.exists() }?.readText()
      } catch (_: java.io.IOException) {
        null
      } ?: ""
      return JSONObject().put("available", Native.available).put("running", p != null).put("step", p?.first ?: "").put("part", (p?.second ?: 0f).toDouble())
        .put("report", report).toString()
    }
  }
}
