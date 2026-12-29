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
  private val shown = mutableSetOf<String>()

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

  @Synchronized fun tell(event: JSONObject) {
    val kind = event.getString("kind")
    if (event.getString("phase") == "end") {
      if (shown.remove(kind)) manager.cancel(kind, ID)
      return
    }
    if (event.getBoolean("sound")) beep()
    if (event.getBoolean("vibrate")) vibrate()
    if (event.getBoolean("notify")) notice(kind, event.getString("text"))
  }

  @Synchronized fun quiet() {
    shown.forEach { manager.cancel(it, ID) }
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

  private fun notice(kind: String, text: String) {
    if (Build.VERSION.SDK_INT >= 33 &&
      ContextCompat.checkSelfPermission(context, Manifest.permission.POST_NOTIFICATIONS) != PackageManager.PERMISSION_GRANTED) return
    shown += kind
    manager.notify(kind, ID, NotificationCompat.Builder(context, CHANNEL)
      .setSmallIcon(R.drawable.scanner_link)
      .setContentTitle("Way and map")
      .setContentText(text)
      .setStyle(NotificationCompat.BigTextStyle().bigText(text))
      .setVisibility(NotificationCompat.VISIBILITY_PUBLIC)
      .setAutoCancel(true)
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
