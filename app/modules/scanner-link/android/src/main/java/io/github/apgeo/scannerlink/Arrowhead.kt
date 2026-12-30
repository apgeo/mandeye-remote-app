package io.github.apgeo.scannerlink

import kotlin.math.abs
import kotlin.math.cos
import kotlin.math.hypot
import kotlin.math.max
import kotlin.math.sin

// The sign for the scanner in the picture: an arrowhead that lies flat in space, with the same size on the screen at every zoom.
// app/src/live/arrowhead.ts does the same in a browser, and is checked with the same numbers. No Android parts here.

private val SHAPE = listOf(1f to 0f, -0.75f to 0.65f, -0.35f to 0f, -0.75f to -0.65f) // tip, left, notch, right: forward and to the left
private val TRIANGLES = intArrayOf(0, 1, 2, 0, 2, 3)
private const val FLATTEST = 0.75f // height by width of what lies flat: seen from lower down it is not drawn flatter, or its tip could not be told from its corners
private const val EDGE = 0.14f // of the size
private const val STEEPEST = 0.2f // length of "forward" seen from above, up to which only the sides of the scanner tell where it points
private const val STEEP = 0.5f // from which "forward" alone does

/**
 * Where the scanner points to, seen from above: x, y of length 1. When it looks steeply up or down, "forward" says nothing any more and would
 * swing to and fro. Its left side still does: forward is at a right angle to it.
 * @param pose 4x4, column by column
 * @param before the last answer, because the sides alone leave two ways
 */
fun heading(pose: FloatArray, before: FloatArray?): FloatArray {
  val flat = hypot(pose[0], pose[1])
  val straight = ((flat - STEEPEST) / (STEEP - STEEPEST)).coerceIn(0f, 1f)
  var x = if (straight > 0) pose[0] / flat * straight else 0f
  var y = if (straight > 0) pose[1] / flat * straight else 0f
  if (straight < 1) {
    val (sideX, sideY) = pose[5] to -pose[4]
    val like = before ?: pose
    val length = hypot(sideX, sideY).let { if (it > 0) it else 1f }
    val f = (1 - straight) / length * if (sideX * like[0] + sideY * like[1] < 0) -1 else 1
    x += f * sideX
    y += f * sideY
  }
  val length = hypot(x, y)
  return if (length > 0.001f) floatArrayOf(x / length, y / length) else before ?: floatArrayOf(1f, 0f)
}

/** Remembers the last answer, but only for one view: in the map the scanner points elsewhere than in the live view. */
class Heading {
  private var last: FloatArray? = null
  private var map = false

  fun forget() {
    last = null
  }

  fun of(pose: FloatArray, map: Boolean): FloatArray {
    if (map != this.map) last = null
    this.map = map
    return heading(pose, last).also { last = it }
  }
}

/** Two times two triangles as x, y in pixels from the place of the scanner, y upwards: first the dark edge, then the arrowhead. turn, height: of the viewer, in degrees */
fun arrowhead(heading: FloatArray, turn: Float, height: Float, size: Float): FloatArray {
  val a = Math.toRadians(turn.toDouble()).toFloat()
  val (dx, dy) = heading
  val from = if (height < 0) -1 else 1 // seen from below, what is further forward is lower in the picture
  val steep = from * max(FLATTEST, abs(sin(Math.toRadians(height.toDouble())).toFloat()))
  val inner = SHAPE.map { (f, l) ->
    val (x, y) = f * dx - l * dy to f * dy + l * dx
    size * (sin(a) * x - cos(a) * y) to size * steep * (cos(a) * x + sin(a) * y)
  }
  fun normal(p: Pair<Float, Float>, q: Pair<Float, Float>): Pair<Float, Float> {
    val f = from / hypot(q.first - p.first, q.second - p.second)
    return f * (q.second - p.second) to -f * (q.first - p.first)
  }
  val outer = inner.mapIndexed { i, p ->
    val (m, n) = normal(inner[(i + 3) % 4], p) to normal(p, inner[(i + 1) % 4])
    val f = EDGE * size / max(0.25f, 1 + m.first * n.first + m.second * n.second) // not endlessly long at a sharp corner
    p.first + f * (m.first + n.first) to p.second + f * (m.second + n.second)
  }
  return listOf(outer, inner).flatMap { shape -> TRIANGLES.flatMap { i -> shape[i].toList() } }.toFloatArray()
}
