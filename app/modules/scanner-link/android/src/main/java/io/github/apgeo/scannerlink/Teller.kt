package io.github.apgeo.scannerlink

import android.Manifest
import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.Context
import android.content.pm.PackageManager
import android.media.AudioManager
import android.media.ToneGenerator
import android.os.Build
import android.os.VibrationEffect
import android.os.Vibrator
import androidx.core.app.NotificationCompat
import androidx.core.app.NotificationManagerCompat
import androidx.core.content.ContextCompat
import org.json.JSONObject

/** Sound, vibration and notifications for the events of the calculation. Each event says itself which of them it wants. */
class Teller(private val context: Context) {
  private val manager = NotificationManagerCompat.from(context)
  private class Shown(val text: String, val began: Long)
  private val shown = mutableMapOf<String, Shown>() // problems that have not ended
  private val posted = mutableSetOf<String>()

  init {
    if (Build.VERSION.SDK_INT >= 26) {
      // Silent, because sound and vibration are made here, as the settings say.
      manager.createNotificationChannel(NotificationChannel(CHANNEL, "Way and map", NotificationManager.IMPORTANCE_DEFAULT).apply {
        setSound(null, null)
        enableVibration(false)
        lockscreenVisibility = Notification.VISIBILITY_PUBLIC
      })
    }
  }

  /** @param at when it happened, ms since 1970  @param goesOn for an end: whether things are well again, or just nobody looks any more */
  @Synchronized fun tell(event: JSONObject, at: Long, goesOn: Boolean = true) {
    val kind = event.getString("kind")
    if (event.getString("phase") == "end") {
      val was = shown.remove(kind) ?: return
      // Opened or dismissed: it must not come back.
      if (context.getSystemService(NotificationManager::class.java).activeNotifications.none { it.tag == kind && it.id == ID }) return
      notice(kind, afterwards(kind, was.text, was.began, goesOn), true)
      return
    }
    if (event.getBoolean("sound")) beep()
    if (event.getBoolean("vibrate")) vibrate()
    if (event.getBoolean("notify")) {
      val text = event.getString("text")
      shown[kind] = Shown(text, shown[kind]?.began ?: at)
      notice(kind, text, false)
    }
  }

  @Synchronized fun quiet() {
    posted.forEach { manager.cancel(it, ID) }
    posted.clear()
    shown.clear()
  }

  private fun beep() {
    try {
      val tone = ToneGenerator(AudioManager.STREAM_NOTIFICATION, 100)
      tone.startTone(ToneGenerator.TONE_PROP_BEEP2, 400)
      android.os.Handler(android.os.Looper.getMainLooper()).postDelayed({ tone.release() }, 600)
    } catch (_: RuntimeException) {
      // no free sound channel
    }
  }

  private fun vibrate() {
    @Suppress("DEPRECATION")
    val v = context.getSystemService(Context.VIBRATOR_SERVICE) as Vibrator
    val pattern = longArrayOf(0, 500, 200, 500)
    @Suppress("DEPRECATION")
    if (Build.VERSION.SDK_INT >= 26) v.vibrate(VibrationEffect.createWaveform(pattern, -1)) else v.vibrate(pattern, -1)
  }

  private fun notice(kind: String, text: String, silent: Boolean) {
    if (Build.VERSION.SDK_INT >= 33 &&
      ContextCompat.checkSelfPermission(context, Manifest.permission.POST_NOTIFICATIONS) != PackageManager.PERMISSION_GRANTED) return
    posted += kind
    manager.notify(kind, ID, NotificationCompat.Builder(context, CHANNEL)
      .setSmallIcon(R.drawable.scanner_link)
      .setContentTitle("Way and map")
      .setContentText(text)
      .setStyle(NotificationCompat.BigTextStyle().bigText(text))
      .setVisibility(NotificationCompat.VISIBILITY_PUBLIC)
      .setAutoCancel(true)
      .setSilent(silent)
      .setContentIntent(context.packageManager.getLaunchIntentForPackage(context.packageName)?.let {
        PendingIntent.getActivity(context, 0, it, PendingIntent.FLAG_IMMUTABLE)
      })
      .build())
  }

  private companion object {
    const val CHANNEL = "odometry"
    const val ID = 3
  }
}
