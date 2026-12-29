package io.github.apgeo.scannerlink

import android.annotation.SuppressLint
import android.content.Context
import android.graphics.Bitmap
import android.opengl.GLES20
import android.opengl.GLSurfaceView
import android.opengl.Matrix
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
import java.util.concurrent.ConcurrentLinkedQueue
import javax.microedition.khronos.egl.EGLConfig
import javax.microedition.khronos.opengles.GL10

/**
 * What the lidar sees now, or the map that grows while walking. Points go from the network straight to the graphics
 * chip, not through JavaScript. Streams only while visible; the scanner goes on with the map meanwhile.
 */
@SuppressLint("ViewConstructor")
class LiveView(context: Context, appContext: AppContext) : ExpoView(context, appContext) {
  /**
   * state: connecting | live | silent | unavailable | failed (the calculation on the phone); pictures: per second; missed: lidar packets in the last second;
   * for the map also tracking: 0 waiting, 1 following, 2 poor view, 3 lost; breaks; walked: metres; place: x, y, z
   */
  val onInfo by EventDispatcher()
  /** data: a JPEG data URL */
  val onPicture by EventDispatcher()
  override val shouldUseAndroidLayout = true

  var pointsPerSecond = 40_000
  private var map = false
  private var begin = false
  private var pictureNumber = 0
  private val renderer = PointRenderer(16 * context.resources.displayMetrics.density, ::report)
  private val surface = GLSurfaceView(context).apply {
    setEGLContextClientVersion(2)
    setRenderer(renderer)
    renderMode = GLSurfaceView.RENDERMODE_WHEN_DIRTY
  }
  private var stream: Stream? = null

  init {
    addView(surface, LayoutParams(LayoutParams.MATCH_PARENT, LayoutParams.MATCH_PARENT))
    val scale = ScaleGestureDetector(context, object : ScaleGestureDetector.SimpleOnScaleGestureListener() {
      override fun onScale(d: ScaleGestureDetector): Boolean {
        renderer.distance = (renderer.distance / d.scaleFactor).coerceIn(1f, 80f)
        return true
      }
    })
    var x = 0f
    var y = 0f
    @SuppressLint("ClickableViewAccessibility")
    surface.setOnTouchListener { _, e ->
      parent?.requestDisallowInterceptTouchEvent(true)
      scale.onTouchEvent(e)
      if (e.actionMasked == MotionEvent.ACTION_MOVE && e.pointerCount == 1 && !scale.isInProgress) {
        renderer.turn = (renderer.turn - (e.x - x) * 0.3f) % 360
        renderer.height = (renderer.height + (e.y - y) * 0.3f).coerceIn(-89f, 89f)
      }
      x = e.x
      y = e.y
      surface.requestRender()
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

  fun setFrom(value: String) {
    renderer.turn = 0f
    renderer.height = if (value == "top") 89f else 25f
    renderer.distance = if (value == "top") 14f else 7f
    surface.requestRender()
  }

  /** x, y, z in m, in the map, and 1 for a problem */
  fun setMarks(value: List<List<Double>>) {
    renderer.marks = markPlaces(value)
    surface.requestRender()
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

  /** As points of the buffers, in cm. A mark with a value that is not a finite number is left out. */
  private fun markPlaces(marks: List<List<Double>>): ByteBuffer {
    val good = marks.filter { m -> m.size >= 3 && (0..2).all { m[it].isFinite() } }
    val out = ByteBuffer.allocateDirect(good.size * LiveMessage.POINT_BYTES).order(ByteOrder.nativeOrder())
    for (m in good) {
      for (k in 0..2) out.putShort((m[k] * 100).toInt().coerceIn(-32000, 32000).toShort())
      out.putShort(if (m.size > 3 && m[3] > 0) 255 else 0) // red
    }
    out.flip()
    return out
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

    private fun tell(state: String, pictures: Int = 0, points: Int = 0, missed: Int = 0, pose: MapMessage.Pose? = null) = post {
      if (running) onInfo(mapOf("state" to state, "pictures" to pictures, "points" to points, "missed" to missed,
        "tracking" to (pose?.status ?: 0), "breaks" to (pose?.breaks ?: 0), "walked" to (pose?.walked ?: 0f)) +
        listOfNotNull(pose?.let { "place" to it.pose.slice(12..14) }))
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
            val message = MapMessage.read(input)
            renderer.add(message)
            last = if (message is MapMessage.Pose) message else if (message === MapMessage.New) null else last
          }
          surface.requestRender()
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
          val new = begin.also { begin = false }
          val path = if (map) "/v1/map" + (if (new) "?new=1" else "") else "/v1/live?points_per_second=$pointsPerSecond"
          val c = Link.open(target.copy(url = LiveMessage.address(target.url)), "GET", path, if (map) 6000 else 3000)
          connection = c
          if (c.responseCode != 200) throw IOException("HTTP ${c.responseCode}")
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
      while (running) {
        val message = MapMessage.read(input)
        renderer.add(message)
        if (message !is MapMessage.Pose) continue
        surface.requestRender()
        val now = SystemClock.elapsedRealtime()
        if (message.status != status || now - told >= 500) {
          tell("live", pose = message)
          told = now
          status = message.status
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
}

private class PointRenderer(private val markSize: Float, private val taken: (ByteBuffer, Int, Int) -> Unit) : GLSurfaceView.Renderer {
  private class Part(val first: Int, val count: Int, val time: Long)

  @Volatile var turn = 0f
  @Volatile var height = 25f
  @Volatile var distance = 7f
  @Volatile var keepMs = 1000L
  @Volatile var pictures = 0L
    private set
  @Volatile private var level = LiveMessage.level(floatArrayOf(0f, 0f, 1f))

  @Volatile var map = false
  @Volatile var marks: ByteBuffer = ByteBuffer.allocateDirect(0) // replaced, never changed
  @Volatile var pictureWanted = false
  private var surfaceWidth = 0
  private var surfaceHeight = 0
  private val waiting = ConcurrentLinkedQueue<LiveMessage>()
  private val waitingMap = ConcurrentLinkedQueue<MapMessage>()
  private val mapParts = mutableListOf<ByteBuffer>() // kept, because Android may discard the graphics memory
  private var mapPoints = 0
  private var mapDrawn = 0
  private var mapBuffer = 0
  private var pose = LiveMessage.level(floatArrayOf(0f, 0f, 1f))
  private val still = LiveMessage.level(floatArrayOf(0f, 0f, 1f))
  private val way = ByteBuffer.allocateDirect(WAY * LiveMessage.POINT_BYTES).order(ByteOrder.nativeOrder())
  private var steps = 0
  private val parts = ArrayDeque<Part>()
  private var next = 0
  private var program = 0
  private var buffer = 0
  private var aspect = 1f
  private val projection = FloatArray(16)
  private val camera = FloatArray(16)
  private val both = FloatArray(16)

  /** The scanner itself: a short line forward and one upward, in cm. */
  private val marker = ByteBuffer.allocateDirect(4 * LiveMessage.POINT_BYTES).order(ByteOrder.nativeOrder()).apply {
    for (p in listOf(listOf(0, 0, 0), listOf(60, 0, 0), listOf(0, 0, 0), listOf(0, 0, 25))) {
      p.forEach { putShort(it.toShort()) }
      putShort(255)
    }
    flip()
  }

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
        mapParts.clear()
        mapPoints = 0
        mapDrawn = 0
        steps = 0
      }
      is MapMessage.Points -> if (mapPoints + m.count <= MAP_CAPACITY) {
        mapParts += m.points
        mapPoints += m.count
      }
      is MapMessage.Pose -> {
        pose = m.pose
        val at = List(3) { (pose[12 + it] * 100).toInt().coerceIn(-32000, 32000) }
        val far = steps == 0 || (0..2).sumOf { k -> (at[k] - way.getShort((steps - 1) * LiveMessage.POINT_BYTES + 2 * k)).let { it * it } } > 100
        if (far && steps < WAY) { // every 10 cm
          at.forEachIndexed { k, v -> way.putShort(steps * LiveMessage.POINT_BYTES + 2 * k, v.toShort()) }
          way.putShort(steps * LiveMessage.POINT_BYTES + 6, 255)
          steps++
        }
      }
    }
  }

  /** Copies what is new into the graphics memory. */
  private fun upload() {
    GLES20.glBindBuffer(GLES20.GL_ARRAY_BUFFER, mapBuffer)
    var at = 0
    for (part in mapParts) {
      val count = part.capacity() / LiveMessage.POINT_BYTES
      if (at >= mapDrawn) {
        part.position(0)
        GLES20.glBufferSubData(GLES20.GL_ARRAY_BUFFER, at * LiveMessage.POINT_BYTES, part.capacity(), part)
      }
      at += count
    }
    mapDrawn = mapPoints
  }

  private fun pointers(from: ByteBuffer?) {
    if (from == null) {
      GLES20.glVertexAttribPointer(0, 3, GLES20.GL_SHORT, false, LiveMessage.POINT_BYTES, 0)
      GLES20.glVertexAttribPointer(1, 1, GLES20.GL_UNSIGNED_BYTE, true, LiveMessage.POINT_BYTES, 6)
    } else {
      GLES20.glBindBuffer(GLES20.GL_ARRAY_BUFFER, 0)
      from.position(0)
      GLES20.glVertexAttribPointer(0, 3, GLES20.GL_SHORT, false, LiveMessage.POINT_BYTES, from.slice().order(ByteOrder.nativeOrder()))
      from.position(6)
      GLES20.glVertexAttribPointer(1, 1, GLES20.GL_UNSIGNED_BYTE, true, LiveMessage.POINT_BYTES, from.slice().order(ByteOrder.nativeOrder()))
      from.position(0)
    }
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
    val id = IntArray(2)
    GLES20.glGenBuffers(2, id, 0)
    buffer = id[0]
    mapBuffer = id[1]
    GLES20.glBindBuffer(GLES20.GL_ARRAY_BUFFER, mapBuffer)
    GLES20.glBufferData(GLES20.GL_ARRAY_BUFFER, MAP_CAPACITY * LiveMessage.POINT_BYTES, null, GLES20.GL_DYNAMIC_DRAW)
    mapDrawn = 0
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
    val picture = pictureWanted // asked first, so that this frame has all that was set before
    if (picture) pictureWanted = false
    while (true) take(waitingMap.poll() ?: break)
    if (mapDrawn < mapPoints) upload()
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
    val a = Math.toRadians(turn.toDouble())
    val h = Math.toRadians(height.toDouble())
    val (sinA, cosA) = Math.sin(a).toFloat() to Math.cos(a).toFloat()
    val (sinH, cosH) = Math.sin(h).toFloat() to Math.cos(h).toFloat()
    // from behind the scanner, which looks along x
    val (x, y, z) = if (map) pose.slice(12..14) else listOf(0f, 0f, 0f)
    Matrix.setLookAtM(camera, 0, x - distance * cosH * cosA, y - distance * cosH * sinA, z + distance * sinH, x, y, z, sinH * cosA, sinH * sinA, cosH)
    Matrix.perspectiveM(projection, 0, if (aspect < 1) 70f else 50f, aspect, 0.1f, 400f)
    Matrix.multiplyMM(both, 0, projection, 0, camera, 0)

    GLES20.glUseProgram(program)
    GLES20.glUniformMatrix4fv(GLES20.glGetUniformLocation(program, "camera"), 1, false, both, 0)
    val level = GLES20.glGetUniformLocation(program, "level")
    GLES20.glUniformMatrix4fv(level, 1, false, if (map) still else this.level, 0)
    GLES20.glUniform1f(GLES20.glGetUniformLocation(program, "middle"), z)
    GLES20.glEnableVertexAttribArray(0)
    GLES20.glEnableVertexAttribArray(1)
    val fade = GLES20.glGetUniformLocation(program, "fade")
    if (map) {
      GLES20.glBindBuffer(GLES20.GL_ARRAY_BUFFER, mapBuffer)
      pointers(null)
      GLES20.glUniform1f(fade, 0.8f)
      GLES20.glDrawArrays(GLES20.GL_POINTS, 0, mapDrawn)
      GLES20.glDisable(GLES20.GL_DEPTH_TEST) // way and scanner are always seen
      GLES20.glUniform1f(fade, -1f)
      GLES20.glLineWidth(5f)
      pointers(way)
      GLES20.glDrawArrays(GLES20.GL_LINE_STRIP, 0, steps)
      val marked = marks
      if (marked.capacity() > 0) {
        GLES20.glUniform1f(fade, -markSize)
        pointers(marked)
        GLES20.glDrawArrays(GLES20.GL_POINTS, 0, marked.capacity() / LiveMessage.POINT_BYTES)
      }
      GLES20.glUniformMatrix4fv(level, 1, false, pose, 0)
    } else {
      GLES20.glBindBuffer(GLES20.GL_ARRAY_BUFFER, buffer)
      pointers(null)
    }
    if (!map) for (p in parts) {
      GLES20.glUniform1f(fade, 1f - 0.7f * (now - p.time) / keepMs)
      GLES20.glDrawArrays(GLES20.GL_POINTS, p.first, p.count)
    }
    GLES20.glUniform1f(fade, -1f) // white
    pointers(marker)
    GLES20.glLineWidth(6f)
    GLES20.glDrawArrays(GLES20.GL_LINES, 0, 4)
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
    const val MAP_CAPACITY = 1_600_000
    const val WAY = 30_000
    const val VERTEX = """
      uniform mat4 camera, level;
      uniform float fade, middle;
      attribute vec3 place;
      attribute float bright;
      varying vec3 color;
      void main() {
        vec4 p = level * vec4(place * 0.01, 1.0);
        gl_Position = camera * p;
        gl_PointSize = fade < -1.5 ? -fade : clamp(22.0 / gl_Position.w, 2.0, 9.0); // below -1: a mark of that size
        float h = clamp((p.z - middle + 2.0) / 5.0, 0.0, 1.0); // 2 m below to 3 m above the scanner
        vec3 c = h < 0.5 ? mix(vec3(0.15, 0.45, 1.0), vec3(0.2, 0.9, 0.55), h * 2.0) : mix(vec3(0.2, 0.9, 0.55), vec3(1.0, 0.8, 0.2), h * 2.0 - 1.0);
        color = fade < -1.5 ? mix(vec3(1.0, 0.95, 0.0), vec3(1.0, 0.25, 0.2), bright) : fade < 0.0 ? vec3(1.0) : c * (0.6 + 0.4 * min(1.0, bright * 3.0)) * fade;
      }"""
    const val FRAGMENT = """
      precision mediump float;
      varying vec3 color;
      void main() { gl_FragColor = vec4(color, 1.0); }"""
  }
}
