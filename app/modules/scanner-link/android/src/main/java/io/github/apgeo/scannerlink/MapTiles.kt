package io.github.apgeo.scannerlink

import java.nio.ByteBuffer
import java.nio.ByteOrder
import kotlin.math.ceil
import kotlin.math.cos
import kotlin.math.floor
import kotlin.math.hypot
import kotlin.math.max
import kotlin.math.min
import kotlin.math.sin
import kotlin.math.sqrt
import kotlin.math.tan

// The points of a map in cubes, so that a map of any length can be drawn: cubes out of view are skipped, far ones get
// fewer points. app/src/live/tiles.ts does the same in a browser, and is checked with the same numbers. No Android parts here.

/** 0 to 255, the same for all points of a cell of 8 cm. The scanner calculates the same, see spread.py. */
fun rank(x: Int, y: Int, z: Int): Int {
  var h = (x shr 3) * 73856093 xor (y shr 3) * 19349669 xor (z shr 3) * 83492791
  h = (h xor (h ushr 15)) * 0x2c1b3c6d
  return (h xor (h ushr 12)) and 255
}

/** One cube, [corner] in cm. */
class Tile(val corner: IntArray) {
  /** As in the messages: x, y, z from the corner in cm, 16 bits each, brightness; and the rank in the highest byte. */
  var data = LongArray(64)
    private set
  var count = 0
    private set
  /** So many are in the order of their rank; those after them, the newest, are in an order of their own. */
  var sorted = 0
    private set
  /** So many have not changed since the graphics memory got them. */
  var sent = 0
    private set
  val low = intArrayOf(TILE, TILE, TILE)
  val high = IntArray(3)

  fun at(i: Int, axis: Int) = corner[axis] + ((data[i] ushr (16 * axis)).toInt() and 0xFFFF)
  fun rankOf(i: Int) = (data[i] ushr 56).toInt()

  fun add(x: Int, y: Int, z: Int, bright: Int, rank: Int) {
    if (count == data.size) data = data.copyOf(2 * count)
    data[count++] = x.toLong() or (y.toLong() shl 16) or (z.toLong() shl 32) or (bright.toLong() shl 48) or (rank.toLong() shl 56)
    low[0] = min(low[0], x); low[1] = min(low[1], y); low[2] = min(low[2], z)
    high[0] = max(high[0], x); high[1] = max(high[1], y); high[2] = max(high[2], z)
  }

  /** Before drawing: puts what is new in order; everything the first time, and whenever there is much that is new. Returns the first point to send, or [count]. */
  fun settle(): Int {
    if (sent == count) return count
    if (sent == 0 || count - sorted > max(TAIL, sorted / 4)) {
      sorted = 0
      sent = 0
    }
    sort(sorted)
    val first = min(sent, sorted)
    if (sorted == 0) sorted = count
    sent = count
    return first
  }

  /** In the order of their rank any first part of the points is spread evenly. */
  private fun sort(from: Int) {
    val old = data.copyOfRange(from, count)
    val next = IntArray(257)
    for (p in old) next[(p ushr 56).toInt() + 1]++
    next[0] = from
    for (r in 1..256) next[r] += next[r - 1]
    for (p in old) data[next[(p ushr 56).toInt()]++] = p
  }

  fun thin(below: Int) {
    var to = 0
    var left = 0
    for (i in 0 until count) {
      if (rankOf(i) >= below) continue
      data[to++] = data[i]
      if (i < sorted) left = to
    }
    count = to
    sorted = left
    sent = 0
    data = data.copyOf(max(64, to))
  }

  companion object {
    const val TILE = 1000 // cm, the side of a cube
    private const val TAIL = 2048
  }
}

class Tiles(most: Int) {
  val all = HashMap<Long, Tile>()
  var count = 0
    private set
  /** Of all points there were, one in 2 to the power of this is kept. */
  var step = 0
    private set
  var most = most
    set(value) {
      field = value
      fit()
    }

  /** Points as sent, counted from this place in cm. Those of an earlier map (last byte 1) become dark, see the shader in LiveView.kt. */
  fun add(points: ByteBuffer, place: IntArray = IntArray(3)) {
    val p = points.duplicate().order(ByteOrder.LITTLE_ENDIAN)
    val below = 256 shr step
    var tile: Tile? = null
    var last = 0L
    for (i in 0..p.capacity() - LiveMessage.POINT_BYTES step LiveMessage.POINT_BYTES) {
      val x = p.getShort(i) + place[0]
      val y = p.getShort(i + 2) + place[1]
      val z = p.getShort(i + 4) + place[2]
      val r = rank(x, y, z)
      if (r >= below) continue
      val (a, b, c) = Triple(x.floorDiv(Tile.TILE), y.floorDiv(Tile.TILE), z.floorDiv(Tile.TILE))
      val key = ((a + 65536L) * 131072 + b + 65536) * 131072 + c + 65536
      if (tile == null || key != last) {
        tile = all.getOrPut(key) { Tile(intArrayOf(a * Tile.TILE, b * Tile.TILE, c * Tile.TILE)) }
        last = key
      }
      tile.add(x - tile.corner[0], y - tile.corner[1], z - tile.corner[2], if (p.get(i + 7).toInt() == 1) 0 else p.get(i + 6).toInt() and 255, r)
      count++
    }
    fit()
  }

  /** The scanner, or the limit of this phone, gives up every second point. */
  fun thin(to: Int) {
    if (to <= step) return
    step = to
    for (t in all.values) t.thin(256 shr to)
    count = all.values.sumOf { it.count }
  }

  private fun fit() {
    while (count > most && step < 8) thin(step + 1)
  }

  /** How far the map goes from this place, both in cm. */
  fun reach(place: FloatArray): Float = all.values.maxOfOrNull { t ->
    sqrt((0..2).fold(0f) { sum, i -> sum + max(place[i] - t.corner[i], t.corner[i] + Tile.TILE - place[i]).let { it * it } })
  } ?: 0f
}

/** Where the camera is, and what it sees. */
class Camera(turn: Float, height: Float, private val distance: Float, private val place: FloatArray, private val aspect: Float, far: Float = 400f) {
  /** Of the viewer, who looks along x from behind and above. */
  private val right: FloatArray
  private val up: FloatArray
  private val back: FloatArray
  /** 4x4, column by column */
  val matrix = FloatArray(16)
  /** In cm */
  val eye: FloatArray

  init {
    val a = Math.toRadians(turn.toDouble())
    val h = Math.toRadians(height.toDouble())
    right = floatArrayOf(sin(a).toFloat(), -cos(a).toFloat(), 0f)
    up = floatArrayOf((sin(h) * cos(a)).toFloat(), (sin(h) * sin(a)).toFloat(), cos(h).toFloat())
    back = floatArrayOf((-cos(h) * cos(a)).toFloat(), (-cos(h) * sin(a)).toFloat(), sin(h).toFloat())
    val at = FloatArray(3) { place[it] + distance * back[it] }
    eye = FloatArray(3) { 100 * at[it] }
    val near = 0.1f
    val f = 1 / halfHeight()
    val moved = listOf(right, up, back).map { axis -> -(0..2).fold(0f) { sum, i -> sum + axis[i] * at[i] } }
    val (p, q) = (far + near) / (near - far) to 2 * far * near / (near - far)
    for (i in 0..3) {
      matrix[4 * i] = f / aspect * if (i < 3) right[i] else moved[0]
      matrix[4 * i + 1] = f * if (i < 3) up[i] else moved[1]
      val depth = if (i < 3) back[i] else moved[2]
      matrix[4 * i + 2] = p * depth + if (i == 3) q else 0f
      matrix[4 * i + 3] = -depth
    }
  }

  /** Of the picture, at a distance of 1 */
  private fun halfHeight() = tan(Math.toRadians(if (aspect < 1) 35.0 else 25.0)).toFloat()

  /** The place in the middle after the picture was shifted by so many of its [pixels] in height. */
  fun shifted(x: Float, y: Float, pixels: Int): FloatArray {
    val f = 2 * distance * halfHeight() / max(1, pixels)
    return FloatArray(3) { place[it] + f * (y * up[it] - x * right[it]) }
  }

  /** x and y from -1 to 1 after a division by the last one, the distance forward in m; of a point in cm. */
  fun project(x: Float, y: Float, z: Float, out: FloatArray) {
    for (r in 0..3) out[r] = (matrix[r] * x + matrix[4 + r] * y + matrix[8 + r] * z) / 100 + matrix[12 + r]
  }

  private val scratch = FloatArray(4)

  /** True only if nothing of the cube can be in this part of the picture; all of it goes from -1 to 1. */
  fun outside(t: Tile, left: Float = -1f, right: Float = 1f, bottom: Float = -1f, top: Float = 1f): Boolean {
    var all = 63 // the sides that every corner is beyond
    for (i in 0..7) {
      fun side(axis: Int) = (t.corner[axis] + (if (i shr axis and 1 == 1) t.high else t.low)[axis]).toFloat()
      project(side(0), side(1), side(2), scratch)
      val (x, y, z, w) = scratch
      all = all and ((if (x < left * w) 1 else 0) or (if (x > right * w) 2 else 0) or (if (y < bottom * w) 4 else 0) or
        (if (y > top * w) 8 else 0) or (if (z < -w) 16 else 0) or (if (z > w) 32 else 0))
      if (all == 0) return false
    }
    return true
  }
}

/**
 * Joins places (x, y, z in cm and a fourth value) by lines so many pixels wide: two triangles for each line, flat on the
 * screen, with x and y from -100 to 100. Not every graphics chip draws lines that are wider than one pixel.
 */
fun bands(places: FloatArray, camera: Camera, width: Int, height: Int, pixels: Float): FloatArray {
  val out = ArrayList<Float>()
  val a = FloatArray(4)
  val b = FloatArray(4)
  for (i in 4 until places.size step 4) {
    camera.project(places[i - 4], places[i - 3], places[i - 2], a)
    camera.project(places[i], places[i + 1], places[i + 2], b)
    val near = 0.1f
    if (a[3] < near && b[3] < near) continue
    // what is behind the viewer is cut off
    if (a[3] < near) ((near - a[3]) / (b[3] - a[3])).let { f -> for (k in 0..3) a[k] += f * (b[k] - a[k]) }
    if (b[3] < near) ((near - b[3]) / (a[3] - b[3])).let { f -> for (k in 0..3) b[k] += f * (a[k] - b[k]) }
    val (ax, ay) = a[0] / a[3] * width / 2 to a[1] / a[3] * height / 2 // pixels from the middle
    val (bx, by) = b[0] / b[3] * width / 2 to b[1] / b[3] * height / 2
    val length = hypot(bx - ax, by - ay)
    if (length < 0.001f) continue
    val (sx, sy) = -(by - ay) / length * pixels / 2 to (bx - ax) / length * pixels / 2
    for ((x, y) in listOf(ax - sx to ay - sy, ax + sx to ay + sy, bx - sx to by - sy, ax + sx to ay + sy, bx - sx to by - sy, bx + sx to by + sy))
      out += listOf(200 * x / width, 200 * y / height, 0f, places[i + 3])
  }
  return out.toFloatArray()
}

class Chosen(val tile: Tile, val weight: Float) {
  var take = tile.count
}

/**
 * The cubes in view, the nearest first, and how many points of each to draw. Everything, if that is not more than the budget;
 * otherwise a far cube, which covers less of the picture, is thinned before a near one.
 * @return also how many points are in view
 */
fun choose(tiles: Iterable<Tile>, camera: Camera, budget: Int): Pair<List<Chosen>, Int> {
  val list = ArrayList<Chosen>()
  var inView = 0
  for (t in tiles) {
    if (t.count == 0 || camera.outside(t)) continue
    var square = 0f
    for (i in 0..2) {
      val off = max(0f, max(t.corner[i] + t.low[i] - camera.eye[i], camera.eye[i] - t.corner[i] - t.high[i]))
      square += off * off
    }
    list += Chosen(t, 1 / max(square, 10_000f))
    inView += t.count
  }
  if (inView > budget) {
    // the same number of points for the same part of the picture; what a cube does not have is left to the others
    var left = budget.toDouble()
    var weights = list.sumOf { it.weight.toDouble() }
    list.sortBy { it.tile.count / it.weight }
    for (c in list) {
      c.take = min(c.tile.count, max(1, floor(left * c.weight / weights).toInt()))
      left = max(0.0, left - c.take)
      weights -= c.weight
    }
  }
  list.sortByDescending { it.weight }
  return list to inView
}

/** How many points the next picture may have, after one with so many took ms. */
fun nextBudget(budget: Int, drawn: Int, ms: Double, wantedMs: Double, least: Int, most: Int): Int {
  val next = when {
    ms > wantedMs -> min(budget.toDouble(), drawn * max(0.5, wantedMs / ms))
    ms < 0.6 * wantedMs && drawn > 0.9 * budget -> budget * 1.2
    else -> budget.toDouble()
  }
  return Math.round(next.coerceIn(least.toDouble(), max(least, most).toDouble())).toInt()
}

/**
 * The point under the finger, in cm; null if there is none. The nearest to the finger counts, but not one that is hidden
 * behind a wall: first only a small part of the picture is searched, and there what is in front.
 * @param x from the upper left corner of the picture, like y  @param radius how far beside the finger a point may be, in the same unit
 */
fun pick(tiles: Iterable<Tile>, camera: Camera, x: Float, y: Float, width: Int, height: Int, radius: Float): IntArray? {
  class Found(val off: Float, val w: Float, val tile: Tile, val i: Int)
  val (cx, cy) = 2 * x / width - 1 to 1 - 2 * y / height
  val (mx, my) = 2 * radius / width to 2 * radius / height
  val found = ArrayList<Found>()
  val p = FloatArray(4)
  for (t in tiles) {
    if (t.count == 0 || camera.outside(t, cx - mx, cx + mx, cy - my, cy + my)) continue
    for (i in 0 until t.count) {
      camera.project(t.at(i, 0).toFloat(), t.at(i, 1).toFloat(), t.at(i, 2).toFloat(), p)
      val w = p[3]
      if (w < 0.1f) continue
      val off = hypot((p[0] / w - cx) / mx, (p[1] / w - cy) / my)
      if (off <= 1) found += Found(off, w, t, i)
    }
  }
  found.sortBy { it.w }
  for (near in floatArrayOf(0.25f, 0.5f, 1f)) {
    val here = found.filter { it.off <= near }
    if (here.isEmpty()) continue
    var best = here[0] // of the points in front, up to the first gap behind them
    for (k in 1 until here.size) {
      if (here[k].w - here[k - 1].w > max(0.5f, 0.05f * here[k].w)) break
      if (here[k].off < best.off) best = here[k]
    }
    return IntArray(3) { best.tile.at(best.i, it) }
  }
  return null
}

/** The way walked: a place every 10 cm, for very long ways every 20 or more. */
class Way(private val capacity: Int) {
  /** x, y, z in cm and the metres walked until there */
  val data = ByteBuffer.allocateDirect(PLACE_BYTES * capacity).order(ByteOrder.nativeOrder()).asFloatBuffer()!!
  var steps = 0
    private set
  private var gap = 10f

  private fun off(i: Int, x: Float, y: Float, z: Float) =
    sqrt((x - data.get(4 * i)).let { it * it } + (y - data.get(4 * i + 1)).let { it * it } + (z - data.get(4 * i + 2)).let { it * it })

  fun add(x: Float, y: Float, z: Float, walked: Float) {
    if (steps > 0 && off(steps - 1, x, y, z) <= gap) return
    if (steps == capacity) { // every second one is enough
      for (i in 0 until steps step 2) for (k in 0..3) data.put(2 * i + k, data.get(4 * i + k))
      steps = ceil(steps / 2.0).toInt()
      gap *= 2
    }
    floatArrayOf(x, y, z, walked).forEachIndexed { k, v -> data.put(4 * steps + k, v) }
    steps++
  }

  /** Metres walked until the scanner was next to this place for the first time; null without a way. */
  fun walkedTo(x: Float, y: Float, z: Float): Float? {
    val near = ((0 until steps).minOfOrNull { off(it, x, y, z) } ?: return null) + 100 // the way back may lead by a little nearer
    val first = (0 until steps).first { off(it, x, y, z) <= near }
    val passed = (first until steps).firstOrNull { off(it, x, y, z) > near } ?: steps
    return data.get(4 * (first until passed).minByOrNull { off(it, x, y, z) }!! + 3)
  }

  fun clear() {
    steps = 0
    gap = 10f
  }

  companion object {
    const val PLACE_BYTES = 16
  }
}

/** Tells a tap, one finger that neither moves nor stays, from turning, zooming and shifting. A finger in a glove is not quite still. */
class Taps(private val slop: Float, private val longest: Long = 700) {
  private var x = 0f
  private var y = 0f
  private var since = 0L
  /** It may still become one, so nothing may turn yet. */
  var possible = false
    private set

  fun down(x: Float, y: Float, now: Long) {
    this.x = x
    this.y = y
    since = now
    possible = true
  }

  fun move(x: Float, y: Float) {
    if (hypot(x - this.x, y - this.y) > slop) possible = false
  }

  fun cancel() {
    possible = false
  }

  /** @return where the tap was */
  fun up(now: Long): Pair<Float, Float>? = (x to y).takeIf { possible && now - since <= longest }.also { possible = false }
}
