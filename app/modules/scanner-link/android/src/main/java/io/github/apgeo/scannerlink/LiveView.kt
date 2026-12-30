package io.github.apgeo.scannerlink

import android.annotation.SuppressLint
import android.content.Context
import android.graphics.Bitmap
import android.opengl.GLES20
import android.opengl.GLSurfaceView
import android.os.SystemClock
import android.util.Base64
import android.view.MotionEvent
import android.view.ScaleGestureDetector
import android.view.View
import expo.modules.kotlin.AppContext
import expo.modules.kotlin.viewevent.EventDispatcher
import expo.modules.kotlin.views.ExpoView
import java.io.BufferedInputStream
import java.io.ByteArrayOutputStream
import java.io.DataInputStream
import java.io.IOException
import java.nio.ByteBuffer
import java.nio.ByteOrder
import java.nio.FloatBuffer
import java.nio.LongBuffer
import java.util.concurrent.ConcurrentLinkedQueue
import javax.microedition.khronos.egl.EGLConfig
import javax.microedition.khronos.opengles.GL10
import kotlin.math.ceil
import kotlin.math.hypot
import kotlin.math.sqrt

/**
 * What the lidar sees now, or the map that grows while walking. Points go from the network straight to the graphics
 * chip, not through JavaScript. Streams only while visible; the scanner goes on with the map meanwhile.
 */
@SuppressLint("ViewConstructor")
class LiveView(context: Context, appContext: AppContext) : ExpoView(context, appContext) {
  /**
   * state: connecting | live | silent | unavailable | failed (the calculation on the phone); pictures: per second; missed: lidar packets in the last second;
   * for the map also tracking: 0 waiting, 1 following, 2 poor view, 3 lost; breaks; walked: metres; place: x, y, z; map: its number, if known
   */
  val onInfo by EventDispatcher()
  /** data: a JPEG data URL */
  val onPicture by EventDispatcher()
  /** When it changes. share: of the points in view that are drawn; step: one in 2 to the power of this is kept; away: the scanner is not in the middle */
  val onDrawn by EventDispatcher()
  /** picked: at (x, y, z in m), walked (m, if known), mark (or a point); empty when nothing was under the finger */
  val onPick by EventDispatcher()
  override val shouldUseAndroidLayout = true

  var pointsPerSecond = 40_000
  private var map = false
  private var begin = false
  private var pictureNumber = 0
  private val density = context.resources.displayMetrics.density
  private var measuring = false
  private val renderer = PointRenderer(density, ::report) { share, step, away -> post { onDrawn(mapOf("share" to share, "step" to step, "away" to away)) } }
  private val surface = GLSurfaceView(context).apply {
    setEGLContextClientVersion(2)
    setRenderer(renderer)
    renderMode = GLSurfaceView.RENDERMODE_WHEN_DIRTY
  }
  private var stream: Stream? = null
  private val finer = Runnable {
    renderer.finer = true
    surface.requestRender()
  }

  /** A picture now, and one with more points once it has become quiet. */
  private fun draw() {
    renderer.finer = false
    surface.requestRender()
    if (!map) return
    removeCallbacks(finer)
    postDelayed(finer, QUIET_MS)
  }

  init {
    addView(surface, LayoutParams(LayoutParams.MATCH_PARENT, LayoutParams.MATCH_PARENT))
    val scale = ScaleGestureDetector(context, object : ScaleGestureDetector.SimpleOnScaleGestureListener() {
      override fun onScale(d: ScaleGestureDetector): Boolean {
        renderer.distance = (renderer.distance / d.scaleFactor).coerceIn(1f, renderer.farthest)
        return true
      }
    })
    val taps = Taps(TAP_DP * density)
    var x = 0f
    var y = 0f
    var began = 0f to 0f // where the middle of two fingers was
    var shifting = false
    fun middle(e: MotionEvent) = (e.getX(0) + e.getX(1)) / 2 to (e.getY(0) + e.getY(1)) / 2
    @SuppressLint("ClickableViewAccessibility")
    surface.setOnTouchListener { _, e ->
      parent?.requestDisallowInterceptTouchEvent(true)
      scale.onTouchEvent(e)
      when (e.actionMasked) {
        MotionEvent.ACTION_DOWN -> if (measuring) taps.down(e.x, e.y, e.eventTime)
        MotionEvent.ACTION_MOVE -> if (e.pointerCount == 1) taps.move(e.x, e.y)
        MotionEvent.ACTION_UP -> taps.up(e.eventTime)?.let { (tapX, tapY) -> pick(tapX, tapY) }
        else -> taps.cancel()
      }
      if (taps.possible && e.actionMasked != MotionEvent.ACTION_DOWN) return@setOnTouchListener true // not turned yet, so that the point stays under the finger
      if (e.actionMasked == MotionEvent.ACTION_MOVE && e.pointerCount == 1 && !scale.isInProgress) {
        renderer.turn = (renderer.turn - (e.x - x) * 0.3f) % 360
        renderer.height = (renderer.height + (e.y - y) * 0.3f).coerceIn(-89f, 89f)
      }
      if (e.actionMasked == MotionEvent.ACTION_POINTER_UP) { // the finger that is left goes on from where it is
        val left = if (e.actionIndex == 0) 1 else 0
        x = e.getX(left)
        y = e.getY(left)
      } else if (e.pointerCount == 2) {
        val (toX, toY) = middle(e)
        if (e.actionMasked == MotionEvent.ACTION_POINTER_DOWN) {
          began = toX to toY
          shifting = false
        } else if (shifting) {
          val (byX, byY) = toX - x to toY - y
          surface.queueEvent { renderer.shift(byX, byY) }
        } else {
          shifting = hypot(toX - began.first, toY - began.second) > SHIFT_DP * density
        }
        x = toX
        y = toY
      } else {
        x = e.x
        y = e.y
      }
      draw()
      true
    }
  }

  fun setSeconds(value: Float) {
    renderer.keepMs = (value * 1000).toLong()
  }

  /** now | map */
  fun setSource(value: String) {
    if (map == (value == "map")) return
    map = value == "map"
    renderer.map = map
    again()
  }

  /** Every new value begins a new map. */
  fun setMapNumber(value: Int) {
    if (value == 0) return
    begin = true
    again()
  }

  private fun again() {
    if (stream == null) return
    stream?.end()
    stream = Stream().also { it.start() }
  }

  /** Names and units as in src/live/measuring.ts */
  fun setLimits(value: Map<String, Double>) {
    fun points(name: String, times: Int) = value[name]?.let { (it * times).toInt() }
    // At most a third of the memory that Android gives an app, with room for growing.
    points("millions", 1_000_000)?.let { most -> surface.queueEvent { renderer.keep(minOf(most.toLong(), Runtime.getRuntime().maxMemory() / 36).toInt()) } }
    points("least", 1000)?.let { renderer.least = it }
    points("most", 1000)?.let { renderer.most = it }
    value["pictures"]?.let { renderer.wantedMs = 1000 / it }
    value["finger"]?.let { renderer.finger = it.toFloat() * density }
    draw()
  }

  /** The map stays where it is, and a tap tells the point under the finger. */
  fun setMeasuring(value: Boolean) {
    measuring = value
    surface.queueEvent { renderer.hold(value) }
    draw()
  }

  /** x, y, z in m, joined by a line */
  fun setMeasured(value: List<List<Double>>) {
    renderer.measured = places(value) { 2f }
    draw()
  }

  /** The scanner in the middle again. */
  fun follow() {
    surface.queueEvent { renderer.follow() }
    draw()
  }

  private fun pick(x: Float, y: Float) = surface.queueEvent {
    val picked = renderer.pick(x, y)
    post { onPick(if (picked == null) emptyMap() else mapOf("picked" to picked)) }
  }

  fun setFrom(value: String) {
    renderer.turn = 0f
    renderer.height = if (value == "top") 89f else 25f
    renderer.distance = if (value == "top") 14f else 7f
    follow()
  }

  /** x, y, z in m, in the map, and 1 for a problem */
  fun setMarks(value: List<List<Double>>) {
    renderer.marks = places(value) { m -> if (m.size > 3 && m[3] > 0) 1f else 0f } // red
    draw()
  }

  /** Every new value takes one picture. */
  fun setPictureNumber(value: Int) {
    if (value == pictureNumber) return
    pictureNumber = value
    if (value == 0) return
    post { // after the other props of the same change
      if (stream == null) return@post // not seen, so there is nothing to take
      renderer.pictureWanted = true
      surface.requestRender()
    }
  }

  /** For the graphics chip, in cm. A mark with a value that is not a finite number is left out. */
  private fun places(marks: List<List<Double>>, last: (List<Double>) -> Float): FloatBuffer {
    val good = marks.filter { m -> m.size >= 3 && (0..2).all { m[it].isFinite() } }
    return direct(good.flatMap { m -> listOf(m[0].toFloat() * 100, m[1].toFloat() * 100, m[2].toFloat() * 100, last(m)) }.toFloatArray())
  }

  /** Makes the picture of the pixels read from the graphics memory, whose first row is the lowest. Not on the GL thread. */
  private fun report(pixels: ByteBuffer, width: Int, height: Int) {
    Thread {
      val whole = Bitmap.createBitmap(width, height, Bitmap.Config.ARGB_8888)
      whole.copyPixelsFromBuffer(pixels)
      val f = minOf(1f, 800f / maxOf(width, height))
      val small = Bitmap.createBitmap(whole, 0, 0, width, height, android.graphics.Matrix().apply { setScale(f, -f) }, true)
      val out = ByteArrayOutputStream()
      if (small.compress(Bitmap.CompressFormat.JPEG, 80, out)) {
        val data = "data:image/jpeg;base64," + Base64.encodeToString(out.toByteArray(), Base64.NO_WRAP)
        post { onPicture(mapOf("data" to data)) }
      }
    }.start()
  }

  override fun onWindowVisibilityChanged(visibility: Int) {
    super.onWindowVisibilityChanged(visibility)
    if (visibility == View.VISIBLE) start() else stop()
  }

  override fun onDetachedFromWindow() {
    stop()
    super.onDetachedFromWindow()
  }

  private fun start() {
    if (stream != null) return
    surface.onResume()
    stream = Stream().also { it.start() }
  }

  private fun stop() {
    stream?.end() ?: return
    stream = null
    removeCallbacks(finer)
    renderer.pictureWanted = false // it would otherwise be taken much later
    surface.onPause()
  }

  private inner class Stream : Thread("live-view") {
    @Volatile private var running = true
    @Volatile private var connection: java.net.HttpURLConnection? = null
    private val here = map && Odometry.here

    fun end() {
      running = false
      if (here) Odometry.want(this, false)
      interrupt()
      connection?.let { c -> Thread { c.disconnect() }.start() } // not on the main thread
    }

    private fun tell(state: String, pictures: Int = 0, points: Int = 0, missed: Int = 0, pose: MapMessage.Pose? = null, loading: Float? = null) = post {
      if (running) onInfo(mapOf("state" to state, "pictures" to pictures, "points" to points, "missed" to missed,
        "tracking" to (pose?.status ?: 0), "breaks" to (pose?.breaks ?: 0), "walked" to (pose?.walked ?: 0f)) +
        listOfNotNull(loading?.let { "loading" to it }, pose?.let { "place" to it.pose.slice(12..14) }, renderer.mapNumber?.let { "map" to it.toDouble() }))
    }

    /** The map that this phone calculates itself. It exists whether or not a screen shows it. */
    private fun followHere() {
      if (begin) Odometry.restart()
      begin = false
      Odometry.want(this, true)
      if (!running) return Odometry.want(this, false) // ended in between
      val reader = Odometry.kept.Reader()
      var told = 0L
      var last: MapMessage.Pose? = null
      while (running) {
        reader.next(500)?.let { block ->
          val bytes = java.io.ByteArrayInputStream(block)
          val input = DataInputStream(bytes)
          while (bytes.available() > 0) {
            val message = MapMessage.read(input).let { if (it is MapMessage.New) MapMessage.New(reader.map.toLong()) else it }
            renderer.add(message)
            last = if (message is MapMessage.Pose) message else if (message is MapMessage.New) null else last
          }
          draw()
        }
        val now = SystemClock.elapsedRealtime()
        if (now - told < 500) continue
        told = now
        when (val state = Odometry.state) {
          "live" -> tell("live", pose = last)
          "silent" -> tell("silent")
          "unavailable", "failed" -> tell(state)
          else -> tell("connecting")
        }
      }
    }

    override fun run() {
      if (here) return try {
        followHere()
      } catch (_: InterruptedException) {
        // ended
      }
      while (running) {
        tell("connecting")
        val state = try {
          val target = Link.target ?: throw IOException("Not connected")
          val new = begin
          val path = if (map) "/v1/map?large=1" + (if (new) "&new=1" else "") else "/v1/live?points_per_second=$pointsPerSecond"
          val c = Link.open(target.copy(url = LiveMessage.address(target.url)), "GET", path, if (map) 6000 else 3000)
          connection = c
          if (c.responseCode != 200) throw IOException("HTTP ${c.responseCode}")
          if (new && running) begin = false // only now: without a link the wish would be forgotten
          val input = DataInputStream(BufferedInputStream(c.inputStream, 1 shl 16))
          if (map) follow(input) else show(input)
          "connecting"
        } catch (_: java.net.SocketTimeoutException) {
          "silent" // connected, but the lidar sends nothing
        } catch (_: IOException) {
          "unavailable"
        } finally {
          connection?.disconnect()
        }
        tell(state)
        try {
          sleep(1500)
        } catch (_: InterruptedException) {
          return
        }
      }
    }

    private fun follow(input: DataInputStream) {
      var told = 0L
      var status = -1
      var all = 0 // points of the map so far
      var got = 0
      var pose: MapMessage.Pose? = null
      var complete = true
      while (running) {
        val message = MapMessage.read(input)
        if (!running) return // another one has begun; these points are not of its map
        renderer.add(message)
        when (message) {
          is MapMessage.New -> { all = message.points; got = 0; pose = null }
          is MapMessage.Points -> got += message.count
          is MapMessage.Pose -> pose = message
          is MapMessage.Thin -> {}
        }
        val last = pose ?: continue
        val loading = got < all
        if (message !is MapMessage.Pose && !loading) continue
        val now = SystemClock.elapsedRealtime()
        if (!loading) draw()
        if (last.status != status || now - told >= 500 || complete == loading) {
          if (loading) draw() // for every message would be too much
          tell("live", pose = last, loading = if (loading) got.toFloat() / all else null)
          told = now
          status = last.status
          complete = !loading
        }
      }
    }

    private fun show(input: DataInputStream) {
      var since = SystemClock.elapsedRealtime()
      var drawn = renderer.pictures
      var points = 0
      var missed = 0
      while (running) {
        val message = LiveMessage.read(input)
        if (message.lidar != 0) continue // two lidars need their calibration first
        renderer.add(message)
        surface.requestRender()
        points += message.count
        missed += message.missed
        val now = SystemClock.elapsedRealtime()
        if (now - since >= 1000) {
          tell("live", ((renderer.pictures - drawn) * 1000 / (now - since)).toInt(), points, missed)
          since = now
          drawn = renderer.pictures
          points = 0
          missed = 0
        }
      }
    }
  }

  private companion object {
    const val QUIET_MS = 250L
    const val TAP_DP = 12
    const val SHIFT_DP = 24 // two fingers that only move apart or together never keep their middle exactly
  }
}

/** Memory that the graphics chip can read */
private fun direct(values: FloatArray): FloatBuffer =
  ByteBuffer.allocateDirect(4 * values.size).order(ByteOrder.nativeOrder()).asFloatBuffer().apply { put(values).flip() }

/** @param drawn share, step, away: see [LiveView.onDrawn] */
private class PointRenderer(private val density: Float, private val taken: (ByteBuffer, Int, Int) -> Unit, private val drawn: (Double, Int, Boolean) -> Unit) : GLSurfaceView.Renderer {
  private class Part(val first: Int, val count: Int, val time: Long)
  private class Sent(val buffer: Int, val size: Int)

  @Volatile var turn = 0f
  @Volatile var height = 25f
  @Volatile var distance = 7f
  @Volatile var keepMs = 1000L
  @Volatile var pictures = 0L
    private set
  @Volatile private var level = LiveMessage.level(floatArrayOf(0f, 0f, 1f))

  @Volatile var map = false
  @Volatile var marks: FloatBuffer = FloatBuffer.allocate(0) // replaced, never changed
  @Volatile var measured: FloatBuffer = FloatBuffer.allocate(0)
  @Volatile var least = 150_000
  @Volatile var most = 3_000_000
  @Volatile var wantedMs = 50.0
  @Volatile var finger = 28 * density
  /** The next picture may have more points, because nothing moves. */
  @Volatile var finer = false
  /** How far one can go away, in m: until all of the map is seen. */
  @Volatile var farthest = 80f
    private set
  @Volatile var mapNumber: Long? = null
    private set
  @Volatile var pictureWanted = false
  private var surfaceWidth = 0
  private var surfaceHeight = 0
  private val waiting = ConcurrentLinkedQueue<LiveMessage>()
  private val waitingMap = ConcurrentLinkedQueue<MapMessage>()
  // All below only on the GL thread. The points are kept here too, because Android may discard the graphics memory.
  private var tiles = Tiles(4_000_000)
  private val sent = HashMap<Tile, Sent>()
  private var budget = 500_000
  private var view: Camera? = null // of the last picture
  private var held: FloatArray? = null // the place in the middle, when it is not the scanner's
  private var holding = false
  private var shifted = false
  private var told: Any? = null
  private var pose = LiveMessage.level(floatArrayOf(0f, 0f, 1f))
  private val still = LiveMessage.level(floatArrayOf(0f, 0f, 1f))
  private val way = Way(30_000)
  private val parts = ArrayDeque<Part>()
  private var next = 0
  private var program = 0
  private var buffer = 0
  private var aspect = 1f

  private val heading = Heading() // of the scanner
  private val arrow = direct(FloatArray(48)) // the chip reads from it after the call that names it: it must not be collected meanwhile

  fun add(message: LiveMessage) {
    waiting += message
    while (waiting.size > 40) waiting.poll() // nothing is being drawn
  }

  fun add(message: MapMessage) {
    waitingMap += message
  }

  private fun take(m: MapMessage) {
    when (m) {
      is MapMessage.New -> {
        tiles = Tiles(tiles.most)
        GLES20.glDeleteBuffers(sent.size, IntArray(sent.size).also { ids -> sent.values.forEachIndexed { i, kept -> ids[i] = kept.buffer } }, 0)
        sent.clear()
        way.clear()
        if (m.map == null || m.map != mapNumber) { // the place in the middle was one of another map
          pose = still
          heading.forget()
          follow()
        }
        mapNumber = m.map ?: mapNumber
      }
      is MapMessage.Points -> tiles.add(m.points, m.place)
      is MapMessage.Thin -> tiles.thin(m.step)
      is MapMessage.Pose -> {
        pose = m.pose
        way.add(m.pose[12] * 100, m.pose[13] * 100, m.pose[14] * 100, m.walked)
      }
    }
  }

  fun keep(points: Int) {
    tiles.most = points
  }

  private fun scanner() = pose.copyOfRange(12, 15)

  /** While measuring, the picture must not walk along with the scanner. */
  fun hold(on: Boolean) {
    holding = on
    if (on) held = held ?: scanner() else if (!shifted) held = null
  }

  fun follow() {
    shifted = false
    held = if (holding) scanner() else null
  }

  /** By so many pixels. */
  fun shift(x: Float, y: Float) {
    if (!map) return
    held = view?.shifted(x, y, surfaceHeight) ?: return
    shifted = true
  }

  /** The point of the map, or the mark, that was seen at this pixel. */
  fun pick(x: Float, y: Float): Map<String, Any>? {
    val camera = view ?: return null
    val p = FloatArray(4)
    val shown = marks
    val nearest = (0 until shown.capacity() / 4).map { i ->
      val at = FloatArray(3) { shown.get(4 * i + it) }
      camera.project(at[0], at[1], at[2], p)
      at to if (p[3] > 0) hypot((p[0] / p[3] + 1) * surfaceWidth / 2 - x, (1 - p[1] / p[3]) * surfaceHeight / 2 - y) else Float.MAX_VALUE
    }.minByOrNull { it.second }
    val mark = nearest?.takeIf { it.second <= MARK_DP * density }?.first // marks are seen through walls
    val at = mark ?: pick(tiles.all.values, camera, x, y, surfaceWidth, surfaceHeight, finger)?.let { FloatArray(3) { k -> it[k].toFloat() } } ?: return null
    return mapOf("at" to at.map { it / 100.0 }, "mark" to (mark != null)) + listOfNotNull(way.walkedTo(at[0], at[1], at[2])?.let { "walked" to it.toDouble() })
  }

  /** What is new of a cube goes to the graphics memory when the cube is seen. */
  private fun upload(tile: Tile) {
    val kept = sent[tile]
    if (kept?.size == tile.data.size && tile.sent == tile.count) return
    val id = kept?.buffer ?: IntArray(1).also { GLES20.glGenBuffers(1, it, 0) }[0]
    GLES20.glBindBuffer(GLES20.GL_ARRAY_BUFFER, id)
    val first = tile.settle()
    if (kept?.size == tile.data.size) {
      GLES20.glBufferSubData(GLES20.GL_ARRAY_BUFFER, first * LiveMessage.POINT_BYTES, (tile.count - first) * LiveMessage.POINT_BYTES, LongBuffer.wrap(tile.data, first, tile.count - first))
    } else {
      GLES20.glBufferData(GLES20.GL_ARRAY_BUFFER, tile.data.size * LiveMessage.POINT_BYTES, LongBuffer.wrap(tile.data), GLES20.GL_DYNAMIC_DRAW)
      sent[tile] = Sent(id, tile.data.size)
    }
  }

  /** Points of the graphics memory that is bound now. */
  private fun pointers() {
    GLES20.glVertexAttribPointer(0, 3, GLES20.GL_SHORT, false, LiveMessage.POINT_BYTES, 0)
    GLES20.glVertexAttribPointer(1, 1, GLES20.GL_UNSIGNED_BYTE, true, LiveMessage.POINT_BYTES, 6)
  }

  private fun pointers(from: FloatBuffer) {
    GLES20.glBindBuffer(GLES20.GL_ARRAY_BUFFER, 0)
    for ((index, size, first) in listOf(Triple(0, 3, 0), Triple(1, 1, 3)))
      GLES20.glVertexAttribPointer(index, size, GLES20.GL_FLOAT, false, Way.PLACE_BYTES, from.duplicate().apply { position(first) })
  }

  /** The scanner itself, on the screen. Changes "camera" and "level" */
  private fun drawScanner(camera: Camera, fade: Int, level: Int) {
    val onMap = map // the other thread may change it meanwhile
    val now = if (onMap) pose else this.level
    val pointed = heading.of(now, onMap)
    val at = FloatArray(4)
    if (onMap) camera.project(100 * now[12], 100 * now[13], 100 * now[14], at) else camera.project(0f, 0f, 0f, at)
    if (at[3] < 0.1f || surfaceWidth == 0 || surfaceHeight == 0) return // behind the viewer
    val flat = arrowhead(pointed, turn, height, SCANNER_DP * density)
    GLES20.glUniformMatrix4fv(GLES20.glGetUniformLocation(program, "camera"), 1, false, still, 0)
    GLES20.glUniformMatrix4fv(level, 1, false, still, 0)
    GLES20.glUniform1f(fade, -1f)
    for (v in flat.indices step 2) { // the shader divides by 100
      arrow.put(2 * v, 100 * (at[0] / at[3] + 2 * flat[v] / surfaceWidth))
      arrow.put(2 * v + 1, 100 * (at[1] / at[3] + 2 * flat[v + 1] / surfaceHeight))
      arrow.put(2 * v + 3, if (v < flat.size / 2) 4f else 3f) // dark edge, orange
    }
    pointers(arrow)
    GLES20.glDrawArrays(GLES20.GL_TRIANGLES, 0, flat.size / 2)
  }

  /** The map itself. @return how many points were drawn */
  private fun drawMap(camera: Camera, points: Int, fromCorner: Int, larger: Int, center: FloatArray): Int {
    val (chosen, inView) = choose(tiles.all.values, camera, points)
    for (c in chosen) upload(c.tile) // all before the first is drawn: that is cheaper for the chip
    var count = 0
    for (c in chosen) {
      val t = c.tile
      GLES20.glBindBuffer(GLES20.GL_ARRAY_BUFFER, sent.getValue(t).buffer)
      pointers()
      GLES20.glUniform3f(fromCorner, t.corner[0].toFloat(), t.corner[1].toFloat(), t.corner[2].toFloat())
      GLES20.glUniform1f(larger, minOf(2f, sqrt((t.count shl tiles.step).toFloat() / c.take))) // so that the walls stay closed
      val old = (c.take.toLong() * t.sorted / t.count).toInt()
      if (old > 0) GLES20.glDrawArrays(GLES20.GL_POINTS, 0, old)
      if (c.take > old) GLES20.glDrawArrays(GLES20.GL_POINTS, t.sorted, c.take - old)
      count += c.take
    }
    GLES20.glUniform3f(fromCorner, 0f, 0f, 0f)
    GLES20.glUniform1f(larger, 1f)
    val here = scanner()
    val now = Triple(if (inView == 0) 1.0 else ceil(20.0 * count / inView) / 20, tiles.step, held != null && sqrt((0..2).fold(0f) { sum, i -> sum + (here[i] - center[i]).let { it * it } }) > 1)
    if (now != told) drawn(now.first, now.second, now.third)
    told = now
    return count
  }

  override fun onSurfaceCreated(gl: GL10?, config: EGLConfig?) {
    program = GLES20.glCreateProgram()
    for ((type, source) in listOf(GLES20.GL_VERTEX_SHADER to VERTEX, GLES20.GL_FRAGMENT_SHADER to FRAGMENT)) {
      val shader = GLES20.glCreateShader(type)
      GLES20.glShaderSource(shader, source)
      GLES20.glCompileShader(shader)
      GLES20.glAttachShader(program, shader)
    }
    GLES20.glBindAttribLocation(program, 0, "place")
    GLES20.glBindAttribLocation(program, 1, "bright")
    GLES20.glLinkProgram(program)
    val id = IntArray(1)
    GLES20.glGenBuffers(1, id, 0)
    buffer = id[0]
    sent.clear()
    GLES20.glBindBuffer(GLES20.GL_ARRAY_BUFFER, buffer)
    GLES20.glBufferData(GLES20.GL_ARRAY_BUFFER, CAPACITY * LiveMessage.POINT_BYTES, null, GLES20.GL_DYNAMIC_DRAW)
    parts.clear()
    next = 0
    GLES20.glClearColor(0.063f, 0.078f, 0.094f, 1f)
    GLES20.glEnable(GLES20.GL_DEPTH_TEST)
  }

  override fun onSurfaceChanged(gl: GL10?, width: Int, height: Int) {
    GLES20.glViewport(0, 0, width, height)
    surfaceWidth = width
    surfaceHeight = height
    aspect = width.toFloat() / height.coerceAtLeast(1)
  }

  override fun onDrawFrame(gl: GL10?) {
    val now = SystemClock.elapsedRealtime()
    val began = System.nanoTime()
    val more = finer
    finer = false
    val picture = pictureWanted // asked first, so that this frame has all that was set before
    if (picture) pictureWanted = false
    while (true) take(waitingMap.poll() ?: break)
    GLES20.glBindBuffer(GLES20.GL_ARRAY_BUFFER, buffer)
    while (true) {
      val m = waiting.poll() ?: break
      level = LiveMessage.level(m.gravity)
      if (m.count == 0) continue
      if (next + m.count > CAPACITY) next = 0
      val first = next
      parts.removeAll { it.first < first + m.count && first < it.first + it.count }
      GLES20.glBufferSubData(GLES20.GL_ARRAY_BUFFER, first * LiveMessage.POINT_BYTES, m.count * LiveMessage.POINT_BYTES, m.points)
      parts += Part(first, m.count, now)
      next += m.count
    }
    while (parts.isNotEmpty() && now - parts.first().time > keepMs) parts.removeFirst()

    GLES20.glClear(GLES20.GL_COLOR_BUFFER_BIT or GLES20.GL_DEPTH_BUFFER_BIT)
    val center = if (map) held ?: scanner() else FloatArray(3)
    val reach = if (map) tiles.reach(FloatArray(3) { center[it] * 100 }) / 100 else 0f
    farthest = maxOf(80f, 2 * reach)
    val camera = Camera(turn, height, distance, center, aspect, maxOf(400f, distance + reach))
    view = camera

    GLES20.glUseProgram(program)
    GLES20.glUniformMatrix4fv(GLES20.glGetUniformLocation(program, "camera"), 1, false, camera.matrix, 0)
    val level = GLES20.glGetUniformLocation(program, "level")
    GLES20.glUniformMatrix4fv(level, 1, false, if (map) still else this.level, 0)
    GLES20.glUniform1f(GLES20.glGetUniformLocation(program, "middle"), center[2])
    GLES20.glUniform1f(GLES20.glGetUniformLocation(program, "stretch"), maxOf(1f, distance / 20))
    GLES20.glUniform1f(GLES20.glGetUniformLocation(program, "old"), if (map) 1f else 0f) // dark points are of an earlier map: grey
    val larger = GLES20.glGetUniformLocation(program, "larger")
    val fromCorner = GLES20.glGetUniformLocation(program, "corner")
    GLES20.glUniform1f(larger, 1f)
    GLES20.glUniform3f(fromCorner, 0f, 0f, 0f)
    GLES20.glEnableVertexAttribArray(0)
    GLES20.glEnableVertexAttribArray(1)
    val fade = GLES20.glGetUniformLocation(program, "fade")
    if (map) {
      GLES20.glUniform1f(fade, 0.8f)
      val points = drawMap(camera, if (picture) most else if (more) minOf(4L * budget, most.toLong()).toInt() else budget, fromCorner, larger, center)
      if (points > 0 && !picture && !more) { // how long the graphics chip needs decides about the next picture
        GLES20.glFinish()
        budget = nextBudget(budget, points, (System.nanoTime() - began) / 1e6, wantedMs, least, most)
      }
      GLES20.glDisable(GLES20.GL_DEPTH_TEST) // way and scanner are always seen
      GLES20.glUniform1f(fade, -1f)
      GLES20.glLineWidth(5f)
      pointers(way.data)
      GLES20.glDisableVertexAttribArray(1) // the fourth value of the way is no colour
      GLES20.glVertexAttrib1f(1, 0f)
      GLES20.glDrawArrays(GLES20.GL_LINE_STRIP, 0, way.steps)
      GLES20.glEnableVertexAttribArray(1)
      val line = measured
      if (line.capacity() > 4) {
        val flat = bands(FloatArray(line.capacity()) { line.get(it) }, camera, surfaceWidth, surfaceHeight, 3 * density)
        GLES20.glUniformMatrix4fv(GLES20.glGetUniformLocation(program, "camera"), 1, false, still, 0)
        pointers(direct(flat))
        GLES20.glDrawArrays(GLES20.GL_TRIANGLES, 0, flat.size / 4)
        GLES20.glUniformMatrix4fv(GLES20.glGetUniformLocation(program, "camera"), 1, false, camera.matrix, 0)
      }
      GLES20.glUniform1f(fade, -MARK_DP * density)
      for (places in listOf(marks, line)) if (places.capacity() > 0) {
        pointers(places)
        GLES20.glDrawArrays(GLES20.GL_POINTS, 0, places.capacity() / 4)
      }
    } else {
      GLES20.glBindBuffer(GLES20.GL_ARRAY_BUFFER, buffer)
      pointers()
      for (p in parts) {
        GLES20.glUniform1f(fade, 1f - 0.7f * (now - p.time) / keepMs)
        GLES20.glDrawArrays(GLES20.GL_POINTS, p.first, p.count)
      }
    }
    GLES20.glDisable(GLES20.GL_DEPTH_TEST) // also in the live view the scanner is always seen
    drawScanner(camera, fade, level)
    GLES20.glEnable(GLES20.GL_DEPTH_TEST)
    pictures++
    if (picture && surfaceWidth > 0 && surfaceHeight > 0) {
      val pixels = ByteBuffer.allocateDirect(surfaceWidth * surfaceHeight * 4)
      GLES20.glReadPixels(0, 0, surfaceWidth, surfaceHeight, GLES20.GL_RGBA, GLES20.GL_UNSIGNED_BYTE, pixels)
      taken(pixels, surfaceWidth, surfaceHeight)
    }
  }

  private companion object {
    const val CAPACITY = 300_000
    const val MARK_DP = 16
    const val SCANNER_DP = 24 // from its middle to the tip
    const val VERTEX = """
      uniform mat4 camera, level;
      uniform vec3 corner; // of the cube, in cm
      uniform float fade, middle, stretch, larger, old;
      attribute vec3 place;
      attribute float bright;
      varying vec3 color;
      void main() {
        vec4 p = level * vec4((corner + place) * 0.01, 1.0);
        gl_Position = camera * p;
        gl_PointSize = fade < -1.5 ? -fade : clamp(22.0 / gl_Position.w, 2.0, 9.0) * larger; // below -1: a mark of that size
        float h = clamp(((p.z - middle) / stretch + 2.0) / 5.0, 0.0, 1.0); // 2 m below to 3 m above the scanner, more from far away
        vec3 c = h < 0.5 ? mix(vec3(0.15, 0.45, 1.0), vec3(0.2, 0.9, 0.55), h * 2.0) : mix(vec3(0.2, 0.9, 0.55), vec3(1.0, 0.8, 0.2), h * 2.0 - 1.0);
        color = fade < 0.0 && bright > 2.5 ? bright > 3.5 ? vec3(0.04, 0.03, 0.02) : vec3(1.0, 0.48, 0.0) : fade < 0.0 && bright > 1.5 ? vec3(1.0, 0.35, 0.95) : fade < -1.5 ? mix(vec3(1.0, 0.95, 0.0), vec3(1.0, 0.25, 0.2), bright) : fade < 0.0 ? vec3(1.0) : old > 0.5 && bright < 0.5 ? vec3(0.62, 0.56, 0.68) * (0.6 + 0.4 * h) * fade : c * (0.6 + 0.4 * min(1.0, bright * 3.0)) * fade;
      }"""
    const val FRAGMENT = """
      precision mediump float;
      varying vec3 color;
      void main() { gl_FragColor = vec4(color, 1.0); }"""
  }
}
