package io.github.apgeo.scannerlink

import android.content.ContentUris
import android.content.ContentValues
import android.content.Context
import android.net.Uri
import android.net.wifi.WifiManager
import android.os.Build
import android.os.Environment
import android.os.PowerManager
import android.os.SystemClock
import android.provider.MediaStore
import android.util.Log
import androidx.annotation.RequiresApi
import org.json.JSONObject
import java.io.File
import java.io.FileNotFoundException
import java.io.FileOutputStream
import java.io.IOException
import java.io.OutputStream
import java.net.HttpURLConnection
import java.net.URLEncoder
import java.security.MessageDigest

/** Copies recordings from the scanner to Download/MANDEYE, one survey at a time. Everything it must remember is in a [CopyLog]. */
object Copier {
  private const val TAG = "ScannerLink"
  private const val RESERVE = 300_000_000L // stays free on the phone
  private const val TELL_MS = 500L

  private class Now(val page: String, val waitMs: Long) {
    @Volatile var state = "running" // running | waiting | paused | failed | done
    @Volatile var message: String? = null
    @Volatile var stopped = false
    @Volatile var connection: HttpURLConnection? = null
    var job: CopyJob? = null
    var log: CopyLog? = null // only for the thread that copies
    var thread: Thread? = null
    var speed = 0.0
  }

  @Volatile private var now: Now? = null

  private fun folder(context: Context) = File(context.filesDir, "copies")
  private fun log(context: Context, page: String) =
    CopyLog(File(folder(context), MessageDigest.getInstance("SHA-1").digest(page.toByteArray()).joinToString("") { "%02x".format(it) } + ".log"))
  /** title: folder of the survey; without one, where they all are */
  private fun place(context: Context, title: String = ""): Place = "MANDEYE/$title".trimEnd('/').let {
    if (Build.VERSION.SDK_INT >= 29) Downloads(context, "${Environment.DIRECTORY_DOWNLOADS}/$it")
    else Folder(File(context.getExternalFilesDir(null) ?: context.filesDir, it))
  }
  private fun shown(context: Context) = (if (Build.VERSION.SDK_INT >= 29) "Download" else "Android/data/${context.packageName}/files") + "/MANDEYE/"

  /** A text of the app, for example a log, beside the copies. @return where it is, for people */
  fun saveText(context: Context, name: String, text: String): String {
    val file = CopyJob.folderName(name) + ".txt"
    place(context).store(file, text.toByteArray())
    return shown(context) + file
  }
  private fun running(n: Now?) = n != null && n.state in listOf("running", "waiting")

  @Synchronized fun start(context: Context, page: String, survey: String, title: String, waitMinutes: Int) {
    if (running(now)) throw IllegalStateException("Another recording is being copied.")
    val target = Link.target ?: throw IllegalStateException("Not connected to the scanner.")
    val app = context.applicationContext
    val n = Now(page, waitMinutes * 60_000L)
    now = n
    n.thread = Thread({ run(app, n, target, survey, title) }, "copy").also { it.start() }
  }

  fun stop() {
    val n = now ?: return
    n.stopped = true
    n.connection?.disconnect()
    n.thread?.interrupt()
  }

  private fun run(context: Context, n: Now, target: Target, survey: String, title: String) {
    val wake = context.getSystemService(PowerManager::class.java).newWakeLock(PowerManager.PARTIAL_WAKE_LOCK, "mandeye:copy")
    @Suppress("DEPRECATION")
    val radio = (context.getSystemService(Context.WIFI_SERVICE) as WifiManager).createWifiLock(WifiManager.WIFI_MODE_FULL_HIGH_PERF, "mandeye:copy")
    try {
      wake.acquire(12 * 3600 * 1000L)
      radio.acquire()
      val log = log(context, n.page)
      if (log.head.isEmpty()) log.begin(n.page, survey, CopyLog.freeTitle(folder(context), CopyJob.folderName(title)))
      n.log = log
      copy(context, n, target, log)
    } catch (e: Exception) {
      Log.w(TAG, "copy: $e")
      end(n, "failed", "The phone could not store the files.")
    } finally {
      if (wake.isHeld) wake.release()
      if (radio.isHeld) radio.release()
      tell(context, n)
    }
  }

  private fun end(n: Now, state: String, message: String? = null) {
    n.message = message
    n.state = state
  }

  private fun copy(context: Context, n: Now, target: Target, log: CopyLog) {
    val goOn = { !n.stopped && Link.target == target }
    var told = 0L
    var since = SystemClock.elapsedRealtime()
    var bytes = 0L
    val source = FromScanner(target, log.head[1]) { n.connection = it }
    val job = CopyJob(source, place(context, log.head[2]), log, RESERVE, goOn) {
      val t = SystemClock.elapsedRealtime()
      if (t - told < TELL_MS) return@CopyJob
      told = t
      val done = n.job!!.bytesDone
      if (t - since >= 3000) {
        n.speed = maxOf(0.0, (done - bytes) * 1000.0 / (t - since))
        since = t
        bytes = done
      }
      n.state = "running"
      n.message = null
      tell(context, n)
    }
    n.job = job
    bytes = job.bytesDone
    var pause = 1000L
    var missing = 0
    var before = -1L
    val patience = Patience(n.waitMs)
    while (true) {
      try {
        return if (job.run()) end(n, "done") else stopped(n)
      } catch (e: CopyFailed) {
        return end(n, "failed", e.message)
      } catch (e: NotSent) {
        if (!goOn()) return stopped(n)
        patience.answered()
        when (e.code) {
          409, 503 -> waiting(context, n, e.message)
          404 -> if (++missing > 2) return end(n, "failed", "This recording is not in the scanner now.") // once: the list has changed
          else -> return end(n, "failed", e.message)
        }
      } catch (e: IOException) {
        if (!goOn()) return stopped(n)
        Log.i(TAG, "copy: $e")
        if (job.bytesDone > before) patience.answered()
        if (patience.over(SystemClock.elapsedRealtime())) return end(n, "paused", "No link to the scanner for ${n.waitMs / 60_000} minutes.")
        waiting(context, n, "Waiting for the link to the scanner.")
      }
      pause = if (job.bytesDone > before) 1000L else (pause * 2).coerceAtMost(8000L)
      before = job.bytesDone
      n.speed = 0.0
      try {
        Thread.sleep(pause)
      } catch (e: InterruptedException) {
        // stopped
      }
      if (!goOn()) return stopped(n)
    }
  }

  private fun stopped(n: Now) = end(n, "paused", if (n.stopped) null else "Stopped, because the app is not connected to this scanner any more.")

  private fun waiting(context: Context, n: Now, why: String?) {
    n.message = why
    n.state = "waiting"
    tell(context, n)
  }

  private fun tell(context: Context, n: Now) {
    Link.listener?.invoke("onCopy", describe(context, n.page, n, n.log).toString())
  }

  private fun describe(context: Context, page: String, n: Now?, kept: CopyLog?, there: List<CopyLog.Entry>? = null): JSONObject {
    val log = kept ?: log(context, page)
    val done = there ?: log.entries.values.filter { it.done }
    val job = n?.job
    return JSONObject().put("page", page).put("state", n?.state ?: if (log.complete && there == null) "done" else "paused")
      .put("message", n?.message ?: if (there == null) JSONObject.NULL else "Some of its files are not on the phone any more.")
      .put("files", log.files).put("filesDone", job?.filesDone ?: done.size).put("bytes", log.total).put("bytesDone", job?.bytesDone ?: done.sumOf { it.bytes })
      .put("bytesPerS", n?.speed ?: 0.0)
      .put("place", shown(context) + (log.head.getOrNull(2) ?: ""))
  }

  /** What the phone has of this survey, or null. */
  fun state(context: Context, page: String): String? {
    val n = now?.takeIf { it.page == page }
    val log = log(context, page)
    if (n == null && log.head.isEmpty()) return null
    // the notes say "copied", but files may have been deleted with another app
    if (if (n == null) log.complete else n.state == "done") {
      val there = log.present(place(context, log.head[2]).sizes())
      if (there.size < log.entries.size) return describe(context, page, null, log, there).toString()
    }
    return describe(context, page, n, log).toString()
  }

  /** Only the copy. What is on the scanner's stick stays. */
  fun delete(context: Context, page: String) {
    now?.takeIf { it.page == page }?.let {
      stop()
      it.thread?.join(25_000)
      if (it.thread?.isAlive == true) throw IllegalStateException("The copy could not be stopped.")
    }
    val log = log(context, page)
    val place = place(context, log.head.getOrNull(2) ?: return)
    log.entries.values.forEach { try { place.delete(it.id) } catch (e: Exception) { Log.i(TAG, "delete: $e") } }
    place.tidy()
    log.forget()
    synchronized(this) { if (now?.page == page) now = null }
  }
}

/** The files of a survey over HTTP, bound to the scanner's WiFi. */
private class FromScanner(private val target: Target, survey: String, private val opened: (HttpURLConnection?) -> Unit) : Source {
  private val base = "/v1/surveys/${encode(survey)}/files"

  private fun encode(text: String) = URLEncoder.encode(text, "UTF-8").replace("+", "%20")

  private fun ask(path: String, from: Long): HttpURLConnection {
    val c = Link.open(target, "GET", path, 20000)
    opened(c)
    if (from > 0) c.setRequestProperty("Range", "bytes=$from-")
    c.setRequestProperty("Accept-Encoding", "identity")
    val code = c.responseCode
    if (code == (if (from > 0) 206 else 200)) return c
    val text = c.errorStream?.bufferedReader()?.use { it.readText() } ?: ""
    c.disconnect()
    throw NotSent(code, try { JSONObject(text).getString("message") } catch (e: Exception) { "The scanner answered $code." })
  }

  override fun list(): List<Item> {
    val files = JSONObject(ask(base, 0).inputStream.bufferedReader().use { it.readText() }).getJSONArray("files")
    return (0 until files.length()).map { files.getJSONObject(it) }.map { Item(it.getString("path"), it.getLong("bytes")) }
  }

  override fun open(path: String, from: Long) = ask("$base/${path.split('/').joinToString("/") { encode(it) }}", from).inputStream!!
}

/** The phone's own Downloads folder, where a file manager and a computer find the copies. No permission needed for own files. */
@RequiresApi(29)
private class Downloads(context: Context, private val folder: String) : Place {
  private val resolver = context.contentResolver
  private val table = MediaStore.Downloads.getContentUri(MediaStore.VOLUME_EXTERNAL_PRIMARY)

  override fun free() = Environment.getExternalStorageDirectory().usableSpace

  override fun create(path: String): String {
    val name = path.substringAfterLast('/')
    val relative = "$folder/${path.substringBeforeLast('/', "")}".trimEnd('/') + "/"
    // left over from an attempt whose notes were lost; otherwise Android would call the new one "lidar0001 (1).laz"
    resolver.query(table, arrayOf(MediaStore.MediaColumns._ID), "${MediaStore.MediaColumns.RELATIVE_PATH}=? AND ${MediaStore.MediaColumns.DISPLAY_NAME}=?",
      arrayOf(relative, name), null)?.use { c -> while (c.moveToNext()) resolver.delete(ContentUris.withAppendedId(table, c.getLong(0)), null, null) }
    return resolver.insert(table, ContentValues().apply {
      put(MediaStore.MediaColumns.DISPLAY_NAME, name)
      put(MediaStore.MediaColumns.MIME_TYPE, if (name.endsWith(".txt")) "text/plain" else "application/octet-stream") // so that a tap opens it
      put(MediaStore.MediaColumns.RELATIVE_PATH, relative)
      put(MediaStore.MediaColumns.IS_PENDING, 1)
    })?.toString() ?: throw IOException("no new file")
  }

  override fun size(id: String) = try {
    resolver.openFileDescriptor(Uri.parse(id), "r")?.use { it.statSize } ?: -1
  } catch (e: FileNotFoundException) {
    -1
  } catch (e: SecurityException) { // after the app was installed anew they belong to nobody
    -1
  }

  override fun append(id: String): OutputStream {
    val file = resolver.openFileDescriptor(Uri.parse(id), "rw") ?: throw IOException("no access")
    val out = FileOutputStream(file.fileDescriptor)
    out.channel.position(file.statSize)
    return object : OutputStream() {
      override fun write(b: Int) = out.write(b)
      override fun write(b: ByteArray, off: Int, len: Int) = out.write(b, off, len)
      override fun close() = file.use { out.flush() }
    }
  }

  override fun finish(id: String) {
    if (resolver.update(Uri.parse(id), ContentValues().apply { put(MediaStore.MediaColumns.IS_PENDING, 0) }, null, null) != 1) throw IOException("not finished")
  }

  override fun delete(id: String) {
    resolver.delete(Uri.parse(id), null, null)
  }

  override fun tidy() = removeEmpty(File(Environment.getExternalStorageDirectory(), folder))

  override fun sizes(): Map<String, Long> {
    val found = HashMap<String, Long>()
    resolver.query(table, arrayOf(MediaStore.MediaColumns._ID, MediaStore.MediaColumns.SIZE), "${MediaStore.MediaColumns.RELATIVE_PATH} LIKE ?", arrayOf("$folder/%"), null)
      ?.use { c -> while (c.moveToNext()) found[ContentUris.withAppendedId(table, c.getLong(0)).toString()] = if (c.isNull(1)) -1 else c.getLong(1) }
    return found
  }
}
