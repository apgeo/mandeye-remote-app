package io.github.apgeo.scannerlink

import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.media.AudioAttributes
import android.media.AudioFocusRequest
import android.media.AudioManager
import android.media.MediaPlayer
import android.media.ToneGenerator
import android.net.Uri
import android.os.Build
import android.os.Handler
import android.os.HandlerThread
import android.os.PowerManager
import android.os.SystemClock
import android.os.VibrationEffect
import android.os.Vibrator
import android.provider.Settings
import android.util.Log
import androidx.core.app.NotificationManagerCompat
import org.json.JSONArray
import org.json.JSONObject
import java.io.File
import java.io.IOException

/**
 * Lets warnings sound and vibrate. [SoundPolicy] decides what sounds when, [SoundSettings] what it sounds like. The
 * notifications themselves are silent, because an app cannot change the sound of a channel that exists.
 */
object Announcer {
  const val WARNING = "alert_warning"
  const val CRITICAL = "alert_critical"
  const val WAY = "odometry"
  private const val TAG = "Sounds"
  private const val PREFS = "sounds"
  private const val CHANGES = "changes"
  private const val STATE = "state"
  private const val MOVED = "moved"
  private const val TAPPED = "tapped"
  private const val PHONE_SOUND_BYTES = 20_000_000

  private lateinit var context: Context
  private lateinit var handler: Handler
  private lateinit var audio: AudioManager
  private lateinit var catalogue: SoundCatalogue
  private lateinit var policy: SoundPolicy
  private lateinit var wake: PowerManager.WakeLock
  @Volatile private var settings: SoundSettings? = null
  /** Whether a warning sounds again and again now, so that the app offers to end it. */
  @Volatile var insisting = false
    private set

  // Only for the thread of [handler]:
  private var player: MediaPlayer? = null
  private var playing: Any? = null // one run, or one try
  private var trying = false
  private var focus: AudioFocusRequest? = null
  private val lengths = HashMap<Part, Long>()
  private var saved = ""
  private var boot = 0

  private val prefs get() = context.getSharedPreferences(PREFS, Context.MODE_PRIVATE)

  @Synchronized fun prepare(c: Context) {
    if (settings != null) return
    context = c.applicationContext
    audio = context.getSystemService(AudioManager::class.java)
    wake = context.getSystemService(PowerManager::class.java).newWakeLock(PowerManager.PARTIAL_WAKE_LOCK, "mandeye:sounds").apply { setReferenceCounted(false) }
    if (Build.VERSION.SDK_INT >= 26) channels()
    catalogue = SoundCatalogue(context.assets.open("sounds/messages.json").use { it.readBytes().decodeToString() })
    val now = SoundSettings(catalogue, prefs.getString(CHANGES, null))
    settings = now
    policy = SoundPolicy({ code, critical -> settings!!.parts(code, critical) }, { settings!!.onSilent }, ::length)
    boot = Settings.Global.getInt(context.contentResolver, Settings.Global.BOOT_COUNT, 0)
    policy.restore(prefs.getString(STATE, null), boot)
    handler = Handler(HandlerThread("sounds").apply { start() }.looper)
  }

  @androidx.annotation.RequiresApi(26)
  private fun channels() {
    val manager = context.getSystemService(NotificationManager::class.java)
    fun make(id: String, before: String, name: String, importance: Int) {
      val old = manager.getNotificationChannel(before)
      val blocked = old?.importance == NotificationManager.IMPORTANCE_NONE // the user does not want these
      manager.createNotificationChannel(NotificationChannel(id, name, if (blocked) NotificationManager.IMPORTANCE_NONE else importance).apply {
        setSound(null, null)
        enableVibration(false)
        lockscreenVisibility = Notification.VISIBILITY_PUBLIC
      })
      if (old != null) {
        manager.deleteNotificationChannel(before)
        prefs.edit().putBoolean(MOVED, true).apply()
      }
    }
    make(WARNING, "warnings", "Warnings", NotificationManager.IMPORTANCE_DEFAULT)
    make(CRITICAL, "critical", "Recording at risk", NotificationManager.IMPORTANCE_HIGH)
  }

  // --- what happens ------------------------------------------------------------------------------------------------

  /** Whatever goes wrong here must not end the app, and with it the watching. */
  private fun later(work: (Long) -> Unit) = handler.post {
    try {
      work(SystemClock.elapsedRealtime())
      look()
    } catch (e: Exception) {
      Log.e(TAG, "sounds", e)
    }
  }

  /** With every status. @param on a recording runs, or has just broken off */
  fun recording(on: Boolean) = later { policy.recording(on, it) }

  fun alert(notice: Notice.Show) {
    if (!allowed(if (notice.urgent) CRITICAL else WARNING)) return
    if (settings!!.vibrates(notice.code, notice.urgent)) {
      if (notice.urgent) vibrate(longArrayOf(0, 500, 200, 500, 200, 500), if (notice.atRisk && settings!!.onSilent) AudioAttributes.USAGE_ALARM else AudioAttributes.USAGE_NOTIFICATION)
      else if (audio.ringerMode == AudioManager.RINGER_MODE_VIBRATE) vibrate(longArrayOf(0, 250, 250, 250), AudioAttributes.USAGE_NOTIFICATION) // as Android does instead of a sound
    }
    later { policy.announce(notice.key, notice.code, notice.urgent, notice.atRisk, it, it - (notice.sinceS * 1000).toLong()) }
  }

  fun way(kind: String, sound: Boolean, vibrate: Boolean) {
    if (vibrate && settings!!.vibrates("way_$kind", false)) vibrate(longArrayOf(0, 500, 200, 500), null) // also without notifications
    if (sound && allowed(WAY)) later { policy.announce("way:$kind", "way_$kind", false, false, it) }
  }

  fun over(key: String) = later { policy.end(key, it) }

  /** Somebody has reacted. null: to everything */
  fun quiet(key: String? = null) = later { policy.quiet(key) }

  /** The app was touched. That it is on the screen says nothing: in a pocket, a phone without a lock can show it by itself. */
  fun touched() {
    if (insisting) later { policy.touched(it) }
  }

  /** The intent for tapping a warning, see [opened]. */
  fun tapIntent(c: Context): PendingIntent? = c.packageManager.getLaunchIntentForPackage(c.packageName)?.let {
    PendingIntent.getActivity(c, 1, it.putExtra(TAPPED, true), PendingIntent.FLAG_IMMUTABLE)
  }

  /** @param intent that the app was opened with. The list of recent apps repeats an old one. */
  fun opened(c: Context, intent: Intent?) {
    if (intent?.getBooleanExtra(TAPPED, false) != true || intent.flags and Intent.FLAG_ACTIVITY_LAUNCHED_FROM_HISTORY != 0) return
    prepare(c)
    quiet()
  }

  fun clear() = later { policy.clear() }

  /** A voice note begins or has ended. */
  fun voiceNote() = later { endTry() }

  /** For a notification: its button, and wiping it away. */
  fun quietIntent(c: Context, key: String): PendingIntent = PendingIntent.getBroadcast(c, 0,
    Intent(c, QuietReceiver::class.java).setAction(key), PendingIntent.FLAG_IMMUTABLE)

  private fun allowed(channel: String): Boolean {
    val manager = NotificationManagerCompat.from(context)
    return manager.areNotificationsEnabled() && manager.getNotificationChannelCompat(channel)?.importance != NotificationManagerCompat.IMPORTANCE_NONE
  }

  @Suppress("DEPRECATION")
  private fun vibrate(pattern: LongArray, usage: Int?) {
    val v = context.getSystemService(Context.VIBRATOR_SERVICE) as Vibrator
    val attributes = usage?.let { AudioAttributes.Builder().setUsage(it).build() }
    if (Build.VERSION.SDK_INT >= 26) v.vibrate(VibrationEffect.createWaveform(pattern, -1), attributes) else v.vibrate(pattern, -1, attributes)
    Log.i(TAG, "vibrates")
  }

  // --- playing -----------------------------------------------------------------------------------------------------

  /** A voice note is being recorded, or there is a phone call. */
  private fun blocked() = MediaFiles.isTalking || audio.mode in listOf(AudioManager.MODE_RINGTONE, AudioManager.MODE_IN_CALL, AudioManager.MODE_IN_COMMUNICATION)

  private val looking = Runnable {
    try {
      look()
    } catch (e: Exception) {
      Log.e(TAG, "look", e)
    }
  }

  private fun look() {
    handler.removeCallbacks(looking)
    val step = policy.look(SystemClock.elapsedRealtime(), blocked())
    if (step.stop && !trying) {
      silence()
      Log.i(TAG, "ended early")
    }
    step.run?.let {
      endTry()
      start(it.parts, it.loud, it.mostMs, it.key)
    }
    if (playing == null && (step.againMs ?: Long.MAX_VALUE) > SoundPolicy.PAUSE_MS) rest()
    step.againMs?.let { handler.postDelayed(looking, it) }
    policy.state(boot).let {
      if (it != saved) prefs.edit().putString(STATE, it).apply()
      saved = it
    }
    if (insisting != policy.isInsisting) {
      insisting = policy.isInsisting
      Link.listener?.invoke("onInsisting", insisting.toString())
    }
  }

  private fun start(parts: List<Part>, loud: Boolean, mostMs: Long, name: String) {
    silence()
    val mine = Any()
    playing = mine
    // Asking other apps to be quiet for nothing would be a nuisance.
    val volume = volume(loud)
    val alarm = volume == Volume.ALARM
    if (volume == null || !ask(alarm) && !loud) {
      Log.i(TAG, "not heard: $name")
      handler.post { ended(mine) }
      return
    }
    Log.i(TAG, "plays $name: ${parts.joinToString(" + ") { if (it is Part.Own) it.file else if (it is Part.BuiltIn) it.name else "words" }}, ${if (alarm) "alarm" else "notification"}")
    wake.acquire(60_000)
    MediaFiles.silence()
    next(ArrayDeque(parts), alarm, mine)
    handler.postDelayed({ if (playing === mine) ended(mine) }, mostMs)
  }

  private fun volume(loud: Boolean) = Volume.of(loud, audio.getStreamVolume(AudioManager.STREAM_ALARM),
    if (audio.ringerMode == AudioManager.RINGER_MODE_NORMAL) audio.getStreamVolume(AudioManager.STREAM_NOTIFICATION) else 0)

  /** Whether even a recording at risk could not be heard, although the user wants that. */
  val unheard get() = settings!!.onSilent && volume(true) == null

  private fun next(rest: ArrayDeque<Part>, alarm: Boolean, mine: Any) {
    if (playing !== mine) return
    release()
    val part = rest.removeFirstOrNull() ?: return ended(mine)
    val failed = { e: Any ->
      Log.w(TAG, "cannot play $part: $e")
      if (part is Part.Own) rest.addFirst(Part.BuiltIn(part.instead))
      else if (part is Part.BuiltIn) beep(alarm)
      next(rest, alarm, mine)
    }
    val p = MediaPlayer()
    player = p
    try {
      p.setAudioAttributes(attributes(alarm))
      open(p, part)
      p.setOnCompletionListener { if (player === p) next(rest, alarm, mine) }
      p.setOnErrorListener { _, what, more ->
        if (player === p) failed("$what $more")
        true
      }
      p.prepare()
      p.start()
    } catch (e: Exception) {
      return failed(e)
    }
    if (part is Part.Own) handler.postDelayed({ if (player === p) next(rest, alarm, mine) }, part.mostMs)
  }

  private fun open(p: MediaPlayer, part: Part) = when (part) {
    is Part.Own -> p.setDataSource(file(part.file).path)
    is Part.BuiltIn -> context.assets.openFd("sounds/${part.name}.ogg").use { p.setDataSource(it.fileDescriptor, it.startOffset, it.length) }
    is Part.Words -> context.assets.openFd("sounds/say/${part.code}.ogg").use { p.setDataSource(it.fileDescriptor, it.startOffset, it.length) }
  }

  private fun attributes(alarm: Boolean) = AudioAttributes.Builder().setUsage(if (alarm) AudioAttributes.USAGE_ALARM else AudioAttributes.USAGE_NOTIFICATION)
    .setContentType(AudioAttributes.CONTENT_TYPE_SONIFICATION).build()

  private fun length(parts: List<Part>): Long = parts.sumOf { part ->
    lengths.getOrPut(part) {
      val p = MediaPlayer()
      try {
        open(p, part)
        p.prepare()
        p.duration.toLong().let { if (part is Part.Own) minOf(it, part.mostMs) else it } + 100 // until the next one begins
      } catch (_: Exception) {
        if (part is Part.Own) length(listOf(Part.BuiltIn(part.instead))) else 1000
      } finally {
        p.release()
      }
    }
  }

  private fun beep(alarm: Boolean) {
    try {
      val tone = ToneGenerator(if (alarm) AudioManager.STREAM_ALARM else AudioManager.STREAM_NOTIFICATION, 100)
      tone.startTone(ToneGenerator.TONE_PROP_BEEP2, 400)
      handler.postDelayed({ tone.release() }, 600)
    } catch (_: RuntimeException) {
      // no free sound channel
    }
  }

  private fun ended(mine: Any) {
    if (playing !== mine) return
    silence()
    if (trying) {
      trying = false
      rest()
    } else {
      policy.finished(SystemClock.elapsedRealtime())
      looking.run()
    }
  }

  private fun release() {
    player?.release()
    player = null
  }

  private fun silence() {
    release()
    playing = null
  }

  private fun endTry() {
    if (!trying) return
    trying = false
    silence()
    rest()
  }

  /** @return whether other apps make room */
  private fun ask(alarm: Boolean): Boolean {
    if (Build.VERSION.SDK_INT < 26 || focus != null) return true
    val request = AudioFocusRequest.Builder(AudioManager.AUDIOFOCUS_GAIN_TRANSIENT_MAY_DUCK).setAudioAttributes(attributes(alarm)).build()
    if (audio.requestAudioFocus(request) != AudioManager.AUDIOFOCUS_REQUEST_GRANTED) return false
    focus = request
    return true
  }

  private fun rest() {
    if (Build.VERSION.SDK_INT >= 26) focus?.let { audio.abandonAudioFocusRequest(it) }
    focus = null
    if (wake.isHeld) wake.release()
  }

  // --- settings ----------------------------------------------------------------------------------------------------

  /** Everything for the screen, as JSON. */
  fun settings(): String = settings!!.all().put("changes", settings!!.text)
    .put("files", JSONArray(File(context.filesDir, "sounds").list().orEmpty().filter { !it.endsWith(".part") }))
    .put("alarm_volume", audio.getStreamVolume(AudioManager.STREAM_ALARM)).put("alarm_volume_most", audio.getStreamMaxVolume(AudioManager.STREAM_ALARM))
    .put("blocked", JSONArray(listOf(CRITICAL, WARNING, WAY).filter { !allowed(it) })).toString()

  fun change(changes: String) {
    val new = SoundSettings(catalogue, changes)
    settings = new
    prefs.edit().putString(CHANGES, new.text).apply()
    later { lengths.clear() }
  }

  /** Whether to say once, after an update, where sounds are set now. */
  val moved get() = prefs.getBoolean(MOVED, false)
  fun movedRead() = prefs.edit().remove(MOVED).apply()

  /** Lets a group or message sound as it would now. @return why nothing is heard, or null */
  fun tryOut(place: String): String? {
    val (parts, critical) = settings!!.sample(place)
    val loud = critical && settings!!.onSilent
    if (parts.isEmpty()) return "This one is silent."
    if (blocked()) return "Not now: the phone is in a call or records something."
    if (volume(loud) == null) return if (loud) "Not heard now: this phone is on silent, its alarms too." else "Not heard now: this phone is on silent."
    later {
      if (playing != null && !trying) return@later // a real one
      trying = true
      start(parts, loud, SoundPolicy.LIMIT_MS, "try $place")
    }
    return null
  }

  fun file(name: String) = File(File(context.filesDir, "sounds").apply { mkdirs() }, name)

  /** A copy, because the sound may be removed, or belong to a place that this app may not read later. */
  fun keepPhoneSound(place: String, from: Uri) {
    val file = file(SoundSettings.fileName(place, SoundSettings.PHONE))
    val part = File("$file.part")
    try {
      (context.contentResolver.openInputStream(from) ?: throw IOException("nothing there")).use { input ->
        part.outputStream().use { output ->
          val buffer = ByteArray(1 shl 16)
          var bytes = 0
          while (true) {
            val n = input.read(buffer)
            if (n < 0) break
            bytes += n
            if (bytes > PHONE_SOUND_BYTES) throw IOException("too large")
            output.write(buffer, 0, n)
          }
        }
      }
      MediaPlayer().apply {
        try {
          setDataSource(part.path)
          prepare()
        } finally {
          release()
        }
      }
      if (!part.renameTo(file)) throw IOException("not stored")
    } catch (e: Exception) {
      Log.w(TAG, "sound of the phone: $e")
      throw IOException("This sound cannot be used. Choose another one.")
    } finally {
      part.delete()
    }
    later { lengths.clear() }
  }
}

class QuietReceiver : BroadcastReceiver() {
  override fun onReceive(context: Context, intent: Intent) {
    Announcer.prepare(context)
    Announcer.quiet(intent.action)
  }
}
