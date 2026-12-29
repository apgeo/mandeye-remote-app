package io.github.apgeo.scannerlink

import android.content.Context
import android.os.Build
import android.os.PowerManager
import android.os.SystemClock
import android.util.Log
import org.json.JSONArray
import org.json.JSONObject
import java.text.SimpleDateFormat
import java.io.BufferedInputStream
import java.io.DataInputStream
import java.io.File
import java.io.IOException
import java.net.HttpURLConnection
import java.util.Date
import java.util.Locale
import java.util.TimeZone
import java.util.concurrent.LinkedBlockingDeque
import java.util.concurrent.TimeUnit

/**
 * The way and the map, calculated on this phone from the scanner's points. Runs while a recording runs or a screen shows
 * the map, inside the process that [LinkService] keeps alive.
 */
object Odometry {
  private const val TAG = "Odometry"
  private const val PREFS = "odometry"
  private const val CHANGES = "changes"
  private const val RECORDINGS = "recordings"

  private lateinit var context: Context
  private var changes = "{}"
  /** All settings, as JSON. */
  @Volatile var settings = JSONObject()
    private set
  private lateinit var follow: Follow
  private lateinit var log: EventLog
  private lateinit var teller: Teller
  private var ready = false

  val kept = Kept()
  /** off | connecting | live | silent | unavailable | failed */
  @Volatile var state = "off"
    private set
  @Volatile private var numbers = "{}"
  @Volatile private var mapSince = 0L // ms, time of the phone
  private val open = LinkedHashMap<String, JSONObject>() // problems that have begun and not ended, by kind

  private val wanted = mutableSetOf<Any>()
  private var run: Run? = null
  private var ending: Thread? = null
  @Volatile private var recording: Pair<String, Pair<Double, Long>>? = null // survey, seconds of it at this time of the phone

  @Synchronized fun prepare(c: Context) {
    if (ready) return
    context = c.applicationContext
    val prefs = context.getSharedPreferences(PREFS, Context.MODE_PRIVATE)
    follow = Follow(prefs.getString(RECORDINGS, null))
    log = EventLog(File(context.filesDir, "odometry-events.jsonl"))
    teller = Teller(context)
    changes = prefs.getString(CHANGES, null) ?: "{}"
    if (Native.available) settings = try {
      all(changes)
    } catch (e: IllegalArgumentException) { // from another version of the app
      Log.w(TAG, "settings: ${e.message}")
      changes = "{}"
      all(changes)
    }
    ready = true
  }

  private fun all(changes: String) = JSONObject(String(Native.settings(changes.toByteArray())))

  /** Whether the phone calculates, rather than the scanner. */
  val here get() = Native.available && settings.optString("where", "scanner") != "scanner"

  fun changes() = changes

  /** @param text JSON with what differs from the defaults. Throws IllegalArgumentException with a plain message. */
  @Synchronized fun change(text: String) {
    if (!Native.available) throw IllegalArgumentException("This phone cannot calculate the way itself")
    settings = all(text)
    changes = text
    context.getSharedPreferences(PREFS, Context.MODE_PRIVATE).edit().putString(CHANGES, text).apply()
    restart()
  }

  /** Begins a new map. */
  @Synchronized fun restart() {
    run?.end()
    run = null
    update()
  }

  @Synchronized fun want(who: Any, on: Boolean) {
    if (if (on) !wanted.add(who) else !wanted.remove(who)) return
    update()
  }

  private fun update() {
    ending?.interrupt()
    ending = null
    if (!here || Link.target == null) {
      run?.end()
      run = null
      state = "off"
    } else if (wanted.isNotEmpty()) {
      if (run == null) run = Run(changes).also { it.start() }
    } else if (run != null) {
      // Not at once: whoever comes back in a moment finds the map as it was.
      val wait = (settings.getJSONObject("stream").getDouble("linger_s") * 1000).toLong()
      ending = Thread({
        try {
          Thread.sleep(wait)
          synchronized(this) {
            if (wanted.isEmpty() && !Thread.currentThread().isInterrupted) {
              run?.end()
              run = null
              state = "off"
            }
          }
        } catch (_: InterruptedException) {
          // wanted again
        }
      }, "odometry-end").also { it.isDaemon = true; it.start() }
    }
  }

  /** Called with every status of the scanner. */
  fun onStatus(c: Context, status: JSONObject, busy: Boolean) {
    prepare(c)
    val r = status.optJSONObject("recording")
    val survey = if (r == null || r.isNull("survey_id")) null else r.getString("survey_id")
    recording = survey?.let { it to (r!!.optDouble("elapsed_s", 0.0) to SystemClock.elapsedRealtime()) }
    if (follow.recording(survey)) store()
    want(LinkService::class, busy)
  }

  /** The app has no scanner any more. */
  @Synchronized fun onLeft() {
    if (!ready) return
    wanted.remove(LinkService::class)
    recording = null
    if (follow.recording(null)) store()
    run?.end()
    run = null
    state = "off"
    teller.quiet()
  }

  private fun iso(ms: Long) = SimpleDateFormat("yyyy-MM-dd'T'HH:mm:ss.SSS'Z'", Locale.US).apply { timeZone = TimeZone.getTimeZone("UTC") }.format(Date(ms))
  private fun store() = context.getSharedPreferences(PREFS, Context.MODE_PRIVATE).edit().putString(RECORDINGS, follow.text()).apply()
  private fun elapsed() = recording?.second?.let { (s, at) -> s + (SystemClock.elapsedRealtime() - at) / 1000.0 }

  /** Metres, losses and since when, for one recording; null: not followed at all. */
  fun recording(survey: String): String? = follow.of(survey)
  fun events(): String = log.all()

  fun state(): String = JSONObject().put("available", Native.available).put("where", settings.optString("where", "scanner"))
    .put("state", state).put("numbers", JSONObject(numbers)).put("mapSince", mapSince)
    .put("open", synchronized(open) { JSONArray(open.values.toList()) }).toString()

  private class Run(private val changes: String) {
    private val group = settings.getJSONObject("stream")
    private val samples = settings.getJSONObject("calculation").getInt("samples_per_chunk")
    private val retryMs = (group.getDouble("retry_s") * 1000).toLong()
    private val silentMs = (group.getDouble("silent_s") * 1000).toInt()
    private val both = settings.getString("where") == "both"
    // 10 chunks a second or so; full: the reader waits, and the scanner keeps the rest
    private val queue = LinkedBlockingDeque<ByteArray>(maxOf(10, (group.getDouble("waiting_most_s") * 200 / samples).toInt()))
    private val others = LinkedBlockingDeque<ByteArray>(1000)
    private val threads = ArrayList<Thread>()
    private val connections = java.util.Collections.synchronizedSet(HashSet<HttpURLConnection>())
    @Volatile private var running = true
    private var mine = 0

    fun start() {
      state = "connecting"
      follow.anew()
      mapSince = System.currentTimeMillis()
      mine = kept.clear()
      threads += Thread(::calculate, "odometry")
      threads += Thread(::chunks, "odometry-data")
      if (both) threads += Thread(::scanner, "odometry-scanner")
      threads.forEach { it.start() }
    }

    fun end() {
      running = false
      threads.forEach { it.interrupt() }
      val open = synchronized(connections) { connections.toList() }
      if (open.isNotEmpty()) Thread { open.forEach { it.disconnect() } }.start() // not on the main thread
    }

    private fun follow(path: String, use: (ByteArray) -> Unit) {
      val target = Link.target ?: throw IOException("Not connected")
      val c = Link.open(target.copy(url = LiveMessage.address(target.url)), "GET", path, silentMs)
      connections += c
      try {
        when (c.responseCode) {
          200 -> Unit
          // an older gateway, or one without numpy: it will not change by asking every second
          404, 503 -> throw Unavailable()
          else -> throw IOException("HTTP ${c.responseCode}")
        }
        val input = DataInputStream(BufferedInputStream(c.inputStream, 1 shl 16))
        while (running) use(Messages.read(input))
      } finally {
        connections -= c
        c.disconnect()
      }
    }

    private class Unavailable : IOException()

    private fun again(once: () -> Unit, tell: (String) -> Unit) {
      while (running) {
        var pause = retryMs
        try {
          once()
        } catch (_: InterruptedException) {
          return
        } catch (_: Unavailable) {
          tell("unavailable")
          pause = maxOf(pause, 15_000)
        } catch (_: java.net.SocketTimeoutException) {
          tell("silent")
        } catch (e: IOException) {
          tell("connecting")
          Log.i(TAG, "data: $e")
        }
        try {
          Thread.sleep(pause)
        } catch (_: InterruptedException) {
          return
        }
      }
    }

    private fun chunks() {
      val place = ChunkPlace()
      val thin = Native.finestThinning(changes.toByteArray())
      again({ follow(place.path(thin, samples)) { if (place.accept(it)) queue.put(it) } }) { if (running && state != "failed") state = it }
    }

    private fun scanner() = again({ follow("/v1/map") { if (Messages.kind(it) == "MPP1") others.offer(it) } }) { }

    private fun calculate() {
      val power = context.getSystemService(PowerManager::class.java)
      val wake = power.newWakeLock(PowerManager.PARTIAL_WAKE_LOCK, "mandeye:odometry").apply { setReferenceCounted(false) }
      var handle = 0L
      var looked = 0L
      try {
        handle = Native.create(changes.toByteArray())
        kept.add(mine, Native.messages(handle))
        while (running) {
          val message = queue.poll(1, TimeUnit.SECONDS)
          if (message == null) {
            if (wake.isHeld) wake.release() // nothing to do: LinkService keeps the phone awake during a recording
            continue
          }
          wake.acquire(60_000)
          val now = SystemClock.elapsedRealtime()
          if (now - looked > 5000) {
            looked = now
            if (Build.VERSION.SDK_INT >= 29) Native.heat(handle, power.currentThermalStatus)
          }
          while (true) Native.scanner(handle, others.poll() ?: break)
          val waiting = queue.size * samples / 200.0
          Native.add(handle, message, waiting)
          if (!running) return
          state = "live"
          kept.add(mine, Native.messages(handle))
          val text = String(Native.numbers(handle))
          numbers = text
          tell(JSONArray(String(Native.events(handle))), waiting)
          val n = JSONObject(text)
          follow.step(elapsed()?.minus(waiting)?.coerceAtLeast(0.0), n.getInt("map_cells") > 0, n.getDouble("walked_m"), n.getInt("breaks"))
        }
      } catch (_: InterruptedException) {
        // ended
      } catch (e: RuntimeException) {
        Log.e(TAG, "calculation", e)
        if (running) state = "failed"
      } finally {
        if (handle != 0L) Native.destroy(handle)
        val left = synchronized(open) { open.values.toList() }
        for (e in left) say(JSONObject(e.toString()).put("phase", "end"))
        if (wake.isHeld) wake.release()
        if (recording != null) store() // so that a process ended by Android has lost little
      }
    }

    private fun tell(events: JSONArray, waiting: Double) {
      for (i in 0 until events.length()) {
        val e = events.getJSONObject(i)
        e.put("time", iso(System.currentTimeMillis() - (waiting * 1000).toLong()))
        e.put("survey", recording?.first ?: JSONObject.NULL)
        e.put("elapsed_s", elapsed()?.minus(waiting) ?: JSONObject.NULL)
        say(e)
      }
    }

    private fun say(e: JSONObject) {
      synchronized(open) { if (e.getString("phase") == "end") open.remove(e.getString("kind")) else open[e.getString("kind")] = e }
      log.add(e.toString())
      teller.tell(e)
      Link.listener?.invoke("onOdometryEvent", e.toString())
    }
  }
}
