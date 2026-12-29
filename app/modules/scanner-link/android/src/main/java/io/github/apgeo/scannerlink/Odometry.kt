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

/**
 * The way and the map, calculated on this phone from the scanner's points. Runs while a recording runs or a screen shows
 * the map, inside the process that [LinkService] keeps alive.
 */
object Odometry {
  private const val TAG = "Odometry"
  private const val PREFS = "odometry"
  private const val CHANGES = "changes"
  private const val RECORDINGS = "recordings"
  private const val DROPPED = "dropped"
  private const val WAITING_BYTES = 32_000_000 // an app has 256 MB or so for everything
  private const val DAMAGED_MOST = 5 // messages in a row
  private const val STORE_MS = 60_000
  private const val STRAIGHTEN = 2 // see Native.loop

  private lateinit var context: Context
  private var changes = "{}"
  /** All settings, as JSON. */
  @Volatile var settings = JSONObject()
    private set
  private lateinit var follow: Follow
  private lateinit var log: EventLog
  private lateinit var teller: Teller
  private lateinit var maps: EarlierMaps
  /** The recording in whose map the next one is to go on. */
  @Volatile private var earlier: String? = null
  @Volatile private var unread = false // the map of that one: so it became a new map
  private var recorded: Pair<String, String?>? = null // the recording that runs, with its name
  private var ready = false

  val kept = Kept()
  /** off | connecting | live | silent | unavailable | failed */
  @Volatile var state = "off"
    private set
  @Volatile private var numbers = "{}"
  /** Where the scanner is in the map that this phone calculates */
  val placed = Here()
  @Volatile private var mapSince = 0L // ms, time of the phone
  private val open = LinkedHashMap<String, JSONObject>() // problems that have begun and not ended, by kind
  /** Names of stored settings that this version does not take, until somebody has read them. */
  @Volatile private var dropped = JSONArray()

  private val wanted = mutableSetOf<Any>()
  private var run: Run? = null
  private var ending: Thread? = null
  private val recordings = Recordings()
  /** Whether a recording runs, as far as the phone knows: a lost link does not end it. */
  @Volatile var recordingRuns = false
    private set
  private val stopped = Stopped()
  private var watcher: Thread? = null
  private var scanner: Triple<String, String, String?>? = null
  @Volatile private var stored = 0L

  @Synchronized fun prepare(c: Context) {
    if (ready) return
    context = c.applicationContext
    val prefs = context.getSharedPreferences(PREFS, Context.MODE_PRIVATE)
    follow = Follow(prefs.getString(RECORDINGS, null))
    log = EventLog(File(context.filesDir, "odometry-events.jsonl")) { Log.w(TAG, "events: $it") }
    teller = Teller(context)
    maps = EarlierMaps(File(context.filesDir, "odometry-maps"))
    changes = prefs.getString(CHANGES, null) ?: "{}"
    dropped = JSONArray(prefs.getString(DROPPED, null) ?: "[]")
    if (Native.available) settings = try {
      all(changes)
    } catch (e: IllegalArgumentException) { // from another version of the app
      Log.w(TAG, "settings: ${e.message}")
      val (rest, names) = Values.fitting(changes) { all(it) }
      changes = rest
      dropped = JSONArray(names)
      prefs.edit().putString(CHANGES, changes).putString(DROPPED, dropped.toString()).apply()
      all(changes)
    }
    ready = true
  }

  private fun all(changes: String) = JSONObject(String(Native.settings(changes.toByteArray())))

  /** Whether the phone calculates, rather than the scanner. */
  val here get() = Native.available && settings.optString("where", "scanner") != "scanner"

  fun changes() = changes

  fun droppedRead() {
    dropped = JSONArray()
    context.getSharedPreferences(PREFS, Context.MODE_PRIVATE).edit().remove(DROPPED).apply()
  }

  /** @param text JSON with what differs from the defaults. Throws IllegalArgumentException with a plain message. */
  @Synchronized fun change(text: String) {
    if (!Native.available) throw IllegalArgumentException("This phone cannot calculate the way itself")
    val before = Values.calculation(settings)
    settings = all(text)
    changes = text
    context.getSharedPreferences(PREFS, Context.MODE_PRIVATE).edit().putString(CHANGES, text).apply()
    endProblems { !settings.getJSONObject("checks").getJSONObject(it).getBoolean("on") }
    // How a problem is told does not concern the map, which may be of a recording.
    if (Values.calculation(settings) != before) restart() else update()
    watch()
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

  /** The screen from which a recording is started is open: whether the scanner is still can only be told while calculating. */
  fun beforeStart(open: Boolean) = want("start", open && settings.optJSONObject("rest")?.optBoolean("hints") == true)

  private fun update() {
    ending?.interrupt()
    ending = null
    if (!here || Link.target == null) {
      run?.end()
      run = null
      state = "off"
    } else if (wanted.isNotEmpty()) {
      if (run == null) run = Run(changes, earlier).also { it.start() }
    } else if (run != null) {
      // Not at once: whoever comes back in a moment finds the map as it was.
      val wait = (settings.getJSONObject("stream").getDouble("linger_s") * 1000).toLong()
      ending = thread("odometry-end") {
        Thread.sleep(wait) // interrupted when wanted again
        synchronized(this) {
          if (wanted.isEmpty() && !Thread.currentThread().isInterrupted) {
            run?.end()
            run = null
            state = "off"
          }
        }
      }.also { it.isDaemon = true; it.start() }
    }
  }

  /** An exception that leaves a thread ends the app, and with it the alerts of [LinkService]. */
  private fun thread(name: String, work: () -> Unit) = Thread({
    try {
      work()
    } catch (_: InterruptedException) {
      // ended
    } catch (e: Throwable) {
      Log.e(TAG, name, e)
    }
  }, name)

  private inline fun attempt(what: String, work: () -> Unit) {
    try {
      work()
    } catch (e: Throwable) {
      Log.e(TAG, what, e)
    }
  }

  /** Looks once a second, while a recording runs, whether the calculation goes on. Not in its thread, which may have ended. */
  @Synchronized private fun watch() {
    if (watcher != null || !here || !recordingRuns) return
    watcher = thread("odometry-watch") {
      try {
        do {
          val going = here && recordingRuns
          attempt("stopped") {
            val check = settings.getJSONObject("checks").getJSONObject("stopped")
            val now = SystemClock.elapsedRealtime()
            val silent = stopped.seconds(now)
            // Without a link there is an alert of its own, and what was missed is calculated afterwards.
            val should = going && Link.state == "online" && check.getBoolean("on")
            val phase = stopped.look(now, should, check) ?: return@attempt
            val e = JSONObject().put("id", 0).put("kind", "stopped").put("phase", phase).put("text", Stopped.text(state)).put("value", silent)
            for (k in listOf("x", "y", "z")) e.put(k, JSONObject.NULL) // no place in the map
            tell(e, now, should)
          }
          Thread.sleep(1000)
        } while (going)
      } finally {
        synchronized(this) { watcher = null }
      }
    }.also { it.isDaemon = true; it.start() }
  }

  /** Called with every status of the scanner. Whatever goes wrong here must not disturb the alerts. */
  fun onStatus(c: Context, status: JSONObject, busy: Boolean) = attempt("status") {
    prepare(c)
    val r = status.optJSONObject("recording")
    val survey = if (r == null || r.isNull("survey_id")) null else r.getString("survey_id")
    recordings.status(survey, r?.optDouble("elapsed_s", 0.0) ?: 0.0, SystemClock.elapsedRealtime())
    if (follow.recording(survey)) store()
    val before = recorded
    recorded = survey?.let { it to if (r!!.isNull("survey_name")) null else r.optString("survey_name") }
    if (before != null && before.first != survey) {
      run?.keepFor(before)
      earlier = null // it was for this one
    }
    val begins = busy && !recordingRuns
    recordingRuns = busy
    if (begins && here) {
      TrialService.stop() // it would take the processor from the calculation
      if (state == "failed") restart()
    }
    want(LinkService::class, busy)
    watch()
  }

  /** The app is connected to this scanner from now on. */
  @Synchronized fun onTarget(target: Target) {
    val new = Triple(target.url, target.token, target.ssid)
    if (new == scanner) return
    val first = scanner == null
    scanner = new
    if (!ready) return
    if (first && run == null) return update() // a screen may have been waiting for it
    // The map, the connection and the recording are those of the other one.
    forget()
    restart()
  }

  private fun forget() {
    wanted.remove(LinkService::class)
    recordingRuns = false
    recordings.clear()
    if (follow.recording(null)) store()
  }

  /** The app has no scanner any more. */
  @Synchronized fun onLeft() {
    scanner = null
    if (!ready) return
    forget()
    run?.end()
    run = null
    state = "off"
    teller.quiet()
  }

  fun maps(): String = maps.list()
  fun forgetMap(survey: String) = maps.forget(survey)

  /** The next recording goes on in the map of this one, if it begins at a place known from there. null: it does not. Begins a new map. */
  @Synchronized fun continueMap(survey: String?) {
    if (recordingRuns || earlier == survey) return
    earlier = survey
    unread = false
    restart()
  }

  /** What a person asks of the map that is growing, see [Native.loop]. Done beside the caller. */
  fun loop(what: Int) {
    run?.later { handle -> Native.loop(handle, what) }
  }

  /**
   * Where marks are in the map after it was straightened.
   * @param places JSON: [[time of the phone in ms, x, y, z], ...]  @return [[x, y, z], ...], or null: no map, or it cannot be asked now
   */
  fun moved(places: String): String? = run?.ask { handle, clock ->
    val uptime = SystemClock.elapsedRealtime() - System.currentTimeMillis()
    val all = JSONArray(places)
    for (i in 0 until all.length()) {
      val p = all.getJSONArray(i)
      p.put(0, (clock.lidar(p.getLong(0) + uptime) ?: 0) * 1_000_000)
    }
    String(Native.moved(handle, all.toString().toByteArray()))
  }

  private fun iso(ms: Long) = SimpleDateFormat("yyyy-MM-dd'T'HH:mm:ss.SSS'Z'", Locale.US).apply { timeZone = TimeZone.getTimeZone("UTC") }.format(Date(ms))
  private fun store() {
    stored = SystemClock.elapsedRealtime()
    context.getSharedPreferences(PREFS, Context.MODE_PRIVATE).edit().putString(RECORDINGS, follow.text()).apply()
  }

  /** Metres, losses and since when, for one recording; null: not followed at all. */
  fun recording(survey: String): String? = follow.of(survey)
  fun events(): String = log.all()

  fun state(): String = JSONObject().put("available", Native.available).put("where", settings.optString("where", "scanner"))
    .put("state", state).put("numbers", JSONObject(numbers)).put("mapSince", mapSince).put("dropped", dropped)
    .put("earlier", earlier ?: JSONObject.NULL).put("earlier_unread", earlier != null && unread)
    .put("recording_s", recordings.at(SystemClock.elapsedRealtime())?.second ?: JSONObject.NULL)
    .put("open", synchronized(open) { JSONArray(open.values.toList()) }).toString()

  /** @param at time of the phone, as uptime, at which it was measured  @param goesOn see [Teller.tell] */
  private fun tell(e: JSONObject, at: Long, goesOn: Boolean = true) {
    val time = System.currentTimeMillis() - (SystemClock.elapsedRealtime() - at)
    val then = recordings.at(at)
    e.put("time", iso(time)).put("survey", then?.first ?: JSONObject.NULL).put("elapsed_s", then?.second ?: JSONObject.NULL)
    val kind = e.getString("kind")
    val on = Values.told(e, settings)
    val ends = e.getString("phase") == "end"
    synchronized(open) {
      if (ends) open.remove(kind) ?: return
      else if (on) open[kind] = e
      else return
    }
    // One that fails must not keep the others from telling.
    attempt("log") { log.add(e.toString()) }
    attempt("teller") { teller.tell(e, time, goesOn) }
    attempt("listener") { Link.listener?.invoke("onOdometryEvent", e.toString()) }
  }

  /** Ends the open problems of these kinds, because nobody looks for them any more. */
  private fun endProblems(which: (String) -> Boolean) {
    val left = synchronized(open) { open.values.filter { which(it.getString("kind")) } }
    for (e in left) attempt("end") { tell(JSONObject(e.toString()).put("phase", "end"), SystemClock.elapsedRealtime(), false) }
  }

  private class Run(private val changes: String, private val earlier: String?) {
    private val group get() = settings.getJSONObject("stream") // may change meanwhile
    private val samples = settings.getJSONObject("calculation").getInt("samples_per_chunk")
    private val both = settings.getString("where") == "both"
    private val ran = Values.everyCheck(changes, settings)
    // 10 chunks a second or so; full: the reader waits, and the scanner keeps the rest
    private val queue = Waiting(WAITING_BYTES) { maxOf(10, (group.getDouble("waiting_most_s") * 200 / samples).toInt()) }
    private val others = LinkedBlockingDeque<ByteArray>(1000)
    private val threads = ArrayList<Thread>()
    private val connections = java.util.Collections.synchronizedSet(HashSet<HttpURLConnection>())
    @Volatile private var running = true
    @Volatile private var mine = 0
    private val tasks = java.util.concurrent.ConcurrentLinkedQueue<(Long) -> Unit>()
    private var clock = LidarClock() // of the last chunk

    @Volatile private var keep: Pair<String, String?>? = null
    @Volatile private var ended = 0L // when that recording did

    /** The map is kept for this recording as soon as all of its data is calculated. */
    fun keepFor(recording: Pair<String, String?>) {
      ended = SystemClock.elapsedRealtime()
      keep = recording
      queue.wake()
    }

    private fun keep(handle: Long) = attempt("keep") {
      val (survey, name) = keep ?: return@attempt
      keep = null
      val most = settings.getJSONObject("maps")
      if (most.getInt("keep") == 0) return@attempt
      val map = Native.kept(handle)
      if (map.isEmpty()) return@attempt
      val about = JSONObject().put("survey", survey).put("name", name ?: JSONObject.NULL).put("time", iso(System.currentTimeMillis())).put("metres", JSONObject(numbers).optDouble("walked_m", 0.0))
      maps.save(about, map, most.getInt("keep"), most.getLong("megabytes") * 1_000_000)
    }

    /** Only the thread that calculates may touch the calculation. */
    fun later(task: (Long) -> Unit) {
      tasks += task
      queue.wake()
    }

    fun ask(question: (Long, LidarClock) -> String): String? {
      val answer = java.util.concurrent.CompletableFuture<String?>()
      later { handle -> answer.complete(try { question(handle, clock) } catch (e: Throwable) { Log.e(TAG, "question", e); null }) }
      return try { answer.get(3, java.util.concurrent.TimeUnit.SECONDS) } catch (_: java.util.concurrent.TimeoutException) { null }
    }

    fun start() {
      begin()
      threads += thread("odometry", ::calculate)
      threads += thread("odometry-data", ::chunks)
      if (both) threads += thread("odometry-scanner", ::scanner)
      threads.forEach { it.start() }
    }

    private fun begin() {
      state = "connecting"
      follow.anew()
      mapSince = System.currentTimeMillis()
      placed.clear()
      mine = kept.clear()
    }

    fun end() {
      running = false
      threads.forEach { it.interrupt() }
      val open = synchronized(connections) { connections.toList() }
      if (open.isNotEmpty()) Thread { open.forEach { it.disconnect() } }.start() // not on the main thread
    }

    private fun follow(path: String, use: (ByteArray) -> Unit) {
      val target = Link.target ?: throw IOException("Not connected")
      val c = Link.open(target.copy(url = LiveMessage.address(target.url)), "GET", path, (group.getDouble("silent_s") * 1000).toInt())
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
        var pause = (group.getDouble("retry_s") * 1000).toLong()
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
        } catch (e: Throwable) { // no memory, for example
          tell("connecting")
          Log.e(TAG, "data", e)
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
      val arrivals = Arrivals()
      val thin = Native.finestThinning(changes.toByteArray())
      again({ follow(place.path(thin, samples)) { if (place.accept(it)) queue.put(arrivals.arrived(it, SystemClock.elapsedRealtime())) } }) {
        if (running && state != "failed") state = it
      }
    }

    private fun scanner() = again({ follow("/v1/map?points=0") { if (Messages.kind(it) == "MPP1") others.offer(it) } }) { }

    private fun calculate() {
      val attempts = Attempts()
      while (running) {
        try {
          oneMap()
          return
        } catch (_: InterruptedException) {
          return
        } catch (e: Throwable) {
          Log.e(TAG, "calculation", e)
        }
        if (!running) return
        state = "failed"
        queue.clear() // it may be what was too much, and a new map does not need it
        val pause = attempts.pause(SystemClock.elapsedRealtime()) ?: break
        Thread.sleep(pause)
        synchronized(Odometry) { if (running) begin() } // or it would clear the map of the next run
      }
      if (!running) return
      stopped.gaveUp()
      end() // of the data, too; the state stays
      queue.clear()
    }

    private fun show(handle: Long, at: Long? = null): String {
      val new = Native.messages(handle)
      if (at != null) Messages.last(new, "MPP1")?.let { placed.step(MapMessage.read(java.io.DataInputStream(it.inputStream())), at) }
      if (new.size >= 8 && Messages.kind(new) == "MPX1") mine = kept.replace(mine, new) else kept.add(mine, new)
      return String(Native.numbers(handle)).also { numbers = it }
    }

    /** One map, until it is no longer wanted. Whatever is thrown is for [calculate] to handle. */
    private fun oneMap() {
      val power = context.getSystemService(PowerManager::class.java)
      val wake = power.newWakeLock(PowerManager.PARTIAL_WAKE_LOCK, "mandeye:odometry").apply { setReferenceCounted(false) }
      var handle = 0L
      var looked = 0L
      var damaged = 0
      try {
        handle = Native.create(ran.toByteArray())
        kept.add(mine, Native.messages(handle))
        val given = earlier == null || maps.give(earlier) { Native.earlier(handle, it) } // if not, it is a map as always
        synchronized(Odometry) { if (running) unread = !given } // another one may have been chosen meanwhile
        while (running) {
          val arrived = queue.take(1000)
          var asked = false
          while (true) {
            (tasks.poll() ?: break)(handle)
            asked = true
          }
          if (asked) show(handle)
          // the lidar sends on after a recording, so it must not be waited for silence
          if (keep != null && (arrived == null || arrived.measured(SystemClock.elapsedRealtime()) > ended)) keep(handle)
          if (arrived == null) {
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
          try {
            Native.add(handle, arrived.message, waiting)
            damaged = 0
          } catch (e: IllegalArgumentException) { // one damaged message is no reason to give up the map
            if (++damaged >= DAMAGED_MOST) throw e
            Log.w(TAG, "left out: ${e.message}")
            continue
          }
          if (!running) return
          stopped.calculated()
          state = "live"
          clock = arrived.clock
          val at = arrived.measured(SystemClock.elapsedRealtime())
          val text = show(handle, at)
          val events = JSONArray(String(Native.events(handle)))
          for (i in 0 until events.length()) {
            val e = events.getJSONObject(i)
            tell(e, at)
            if (e.getString("kind") == "loop" && e.getString("phase") == "begin" && settings.optJSONObject("loops")?.optBoolean("automatic") == true &&
              (JSONObject(text).optJSONObject("loop")?.optDouble("gap_m") ?: 0.0) > 0) later { Native.loop(it, STRAIGHTEN) }
          }
          val n = JSONObject(text)
          follow.step(recordings.at(at), Follow.following(n), n.getDouble("walked_m"), n.getInt("breaks"))
          if (follow.changed && now - stored > STORE_MS) store() // so that a process ended by Android has lost little
        }
      } finally {
        if (handle != 0L) {
          if (keep != null) keep(handle)
          Native.destroy(handle)
        }
        attempt("end") { endProblems { it != "stopped" } }
        attempt("wake") { if (wake.isHeld) wake.release() }
        attempt("store") { if (follow.changed) store() }
      }
    }
  }
}
