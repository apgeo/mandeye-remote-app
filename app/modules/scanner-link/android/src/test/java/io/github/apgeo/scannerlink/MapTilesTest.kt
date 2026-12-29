package io.github.apgeo.scannerlink

import org.junit.Assert.assertArrayEquals
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test
import java.nio.ByteBuffer
import java.nio.ByteOrder
import kotlin.math.abs
import kotlin.math.hypot

/** The same numbers as in app/src/live/tiles.test.ts. */
class MapTilesTest {
  private fun points(vararg v: Int): ByteBuffer = ByteBuffer.allocate(2 * v.size).order(ByteOrder.LITTLE_ENDIAN).apply { v.forEach { putShort(it.toShort()) } }

  /** A straight corridor along x: walls at y = -200 and 200 cm, a point every 10 cm in x and z (0 to 240 cm). */
  private fun corridor(metres: Int, most: Int = Int.MAX_VALUE) = Tiles(most).apply {
    for (x in 0 until metres * 100 step 1000) {
      val p = ArrayList<Int>()
      for (i in 0 until 1000 step 10) for (z in 0 until 250 step 10) for (y in listOf(-200, 200)) p += listOf(i, y, z, 255)
      add(points(*p.toIntArray()), intArrayOf(x, 0, 0))
    }
  }

  private fun looking(x: Float, distance: Float = 7f, height: Float = 25f, far: Float = 400f) = Camera(0f, height, distance, floatArrayOf(x, 0f, 1f), 0.5f, far)
  private fun drawn(chosen: List<Chosen>) = chosen.sumOf { it.take }

  @Test fun `the rank of a point is that of the scanner`() {
    val places = listOf(listOf(0, 0, 0), listOf(8, 0, 0), listOf(7, 7, 7), listOf(-1, -1, -1), listOf(100, -250, 30), listOf(31999, -32000, 5), listOf(123456, -98765, 4321))
    assertEquals(listOf(0, 228, 0, 50, 21, 17, 29), places.map { (x, y, z) -> rank(x, y, z) })
  }

  @Test fun `every point is kept, also far away and below zero, and any first part of a cube is even`() {
    val places = listOf(listOf(-1, -1001, 5), listOf(999, 0, 0), listOf(1000, 0, 0), listOf(250_050, -130_025, -4000))
    val tiles = Tiles(Int.MAX_VALUE)
    for (p in places) tiles.add(points(0, 0, 0, 200), p.toIntArray())
    assertEquals(places.toSet(), tiles.all.values.flatMap { t -> List(t.count) { i -> List(3) { t.at(i, it) } } }.toSet())
    assertEquals(200, (tiles.all.values.first().data[0] ushr 48).toInt() and 255)

    val long = corridor(60)
    assertEquals(60 * 10 * 25 * 2, long.count)
    for (t in long.all.values) {
      assertEquals(0, t.settle())
      assertEquals(t.count, t.settle()) // nothing new
      assertTrue((1 until t.sorted).all { t.rankOf(it) >= t.rankOf(it - 1) })
      val left = (0 until t.count / 4).count { t.at(it, 0) - t.corner[0] < 500 } / (t.count / 4.0)
      assertEquals(0.5, left, 0.08)
    }
  }

  @Test fun `what is new in a cube is sent alone, until it is much`() {
    val t = corridor(10).all.values.first { it.count > 2000 }
    t.settle()
    val before = t.count
    for (i in 0 until 100) t.add(i, i, i, 0, i * 37 % 256)
    assertEquals(before, t.settle())
    assertEquals(before, t.sorted)
    for (i in 0 until 3000) t.add(i % 1000, 1, 1, 0, i % 256)
    assertEquals(0, t.settle())
    assertEquals(t.count, t.sorted)
  }

  @Test fun `a map over the limit is thinned everywhere alike and goes on`() {
    val tiles = corridor(400, 60_000) // 200,000 points
    assertEquals(2, tiles.step)
    assertTrue("${tiles.count}", tiles.count in 40_001..60_000)
    val per100 = tiles.all.values.groupBy { it.corner[0] / 10_000 }.map { (_, t) -> t.sumOf { it.count } }
    assertTrue("$per100", per100.max() < 1.1 * per100.min())
    tiles.thin(1) // the scanner says less than what was already done
    assertEquals(2, tiles.step)
    tiles.most = 30_000
    assertEquals(3, tiles.step)
  }

  @Test fun `cubes out of view are skipped, far ones are thinned first, and nothing without need`() {
    val tiles = corridor(400)
    val (all, inView) = choose(tiles.all.values, looking(200f), Int.MAX_VALUE)
    assertEquals(inView, drawn(all))
    assertTrue("$inView", inView > 0.45 * tiles.count && inView < 0.6 * tiles.count) // what is behind is not in view
    val (less, same) = choose(tiles.all.values, looking(200f), 20_000)
    assertEquals(inView, same)
    assertTrue("${drawn(less)}", drawn(less) in 19_001..20_000 + less.size)
    val share = less.map { it.take.toDouble() / it.tile.count }
    assertEquals(1.0, share.first(), 0.0)
    assertTrue("${share.last()}", share.last() < 0.1)
    assertTrue(less.all { it.take >= 1 }) // every part of the map leaves a trace
    // from far above everything is in view
    assertEquals(tiles.count, choose(tiles.all.values, looking(200f, 500f, 89f, 2000f), Int.MAX_VALUE).second)
    assertEquals(0, choose(emptyList(), looking(0f), 10).second)
  }

  @Test fun `the number of points follows the time of a picture`() {
    fun next(budget: Int, points: Int, ms: Double) = nextBudget(budget, points, ms, 50.0, 100_000, 3_000_000)
    assertEquals(500_000, next(1_000_000, 1_000_000, 100.0))
    assertEquals(500_000, next(1_000_000, 1_000_000, 1000.0)) // never faster than by half
    assertEquals(250_000, next(1_000_000, 300_000, 60.0)) // too slow with less than was allowed
    assertEquals(1_000_000, next(1_000_000, 1_000_000, 40.0))
    assertEquals(1_200_000, next(1_000_000, 1_000_000, 20.0))
    assertEquals(1_000_000, next(1_000_000, 200_000, 5.0)) // there were no more to draw
    assertEquals(100_000, next(120_000, 120_000, 900.0))
    assertEquals(3_000_000, next(2_900_000, 2_900_000, 5.0))
  }

  @Test fun `the camera sees the scanner in the middle, forward up and left on the left`() {
    for ((height, distance) in listOf(25f to 7f, 89f to 14f)) {
      val camera = Camera(0f, height, distance, floatArrayOf(1f, 2f, 3f), 0.5f)
      fun at(x: Float, y: Float, z: Float) = FloatArray(4).also { camera.project(100 * x, 100 * y, 100 * z, it) }.let { listOf(it[0] / it[3], it[1] / it[3], it[3]) }
      val middle = at(1f, 2f, 3f)
      assertTrue("$middle", hypot(middle[0], middle[1]) < 1e-5 && abs(middle[2] - distance) < 1e-4)
      assertTrue(at(2f, 2f, 3f)[1] > 0.01 && abs(at(2f, 2f, 3f)[0]) < 1e-5)
      assertTrue(at(1f, 3f, 3f)[0] < -0.01)
      // a point of the middle stays under the fingers that shift the picture
      val (x, y, z) = camera.shifted(40f, -30f, 800).toList()
      val moved = FloatArray(4).also { Camera(0f, height, distance, floatArrayOf(x, y, z), 0.5f).project(100f, 200f, 300f, it) }
      assertEquals(40f, moved[0] / moved[3] * 200, 1.5f)
      assertEquals(30f, moved[1] / moved[3] * 400, 1.5f)
    }
  }

  @Test fun `a line is as wide as wanted, and cut off behind the viewer`() {
    val camera = Camera(0f, 0f, 7f, floatArrayOf(0f, 0f, 0f), 0.5f) // looks along x from x = -7 m
    val flat = bands(floatArrayOf(0f, 100f, 0f, 2f, 0f, -100f, 0f, 2f), camera, 400, 800, 10f)
    assertEquals(6 * 4, flat.size)
    val (x, y) = List(6) { flat[4 * it] * 2 } to List(6) { flat[4 * it + 1] * 4 } // pixels from the middle
    assertEquals(10f, y.max() - y.min(), 0.01f)
    assertEquals(x.max(), -x.min(), 0.01f)
    assertEquals(2f, flat[3], 0f)
    assertEquals(0, bands(floatArrayOf(-800f, 0f, 0f, 2f, -900f, 0f, 0f, 2f), camera, 400, 800, 10f).size)
    val through = bands(floatArrayOf(0f, 100f, 0f, 2f, -900f, 100f, 0f, 2f), camera, 400, 800, 10f)
    assertTrue(through.size == 24 && through.all { it.isFinite() })
  }

  @Test fun `a tap finds the nearest point in front, never empty space`() {
    val tiles = corridor(60)
    val camera = looking(20f)
    fun at(c: Camera, p: List<Int>) = FloatArray(4).also { c.project(p[0].toFloat(), p[1].toFloat(), p[2].toFloat(), it) }.let { (it[0] / it[3] + 1) * 200 to (1 - it[1] / it[3]) * 400 }
    for (p in listOf(listOf(2300, 200, 100), listOf(2500, -200, 50), listOf(3000, 200, 0))) {
      val (x, y) = at(camera, p)
      assertArrayEquals(p.toIntArray(), pick(tiles.all.values, camera, x, y, 400, 800, 28f))
      val near = pick(tiles.all.values, camera, x + 2, y - 2, 400, 800, 28f)!!
      assertTrue(near.toList().toString(), (0..2).sumOf { abs(near[it] - p[it]) } < 60)
    }
    assertNull(pick(tiles.all.values, camera, 200f, 5f, 400, 800, 28f)) // above the walls there is nothing
    // a point hidden behind the near wall is not taken, though the finger is exactly on it
    val behind = listOf(2500, 400, 100)
    val side = Camera(90f, 0f, 7f, floatArrayOf(23f, 0f, 1f), 0.5f) // looks along y
    val both = Tiles(Int.MAX_VALUE).apply { add(points(2300, 200, 100, 0, 2500, 400, 100, 0)) }
    val (x, y) = at(side, behind)
    assertArrayEquals(behind.toIntArray(), pick(both.all.values, side, x, y, 400, 800, 28f)) // alone under the finger
    both.add(points(*(2300 until 2700 step 7).flatMap { i -> (0 until 200 step 7).flatMap { z -> listOf(i, 200, z, 0) } }.toIntArray()))
    assertEquals(200, pick(both.all.values, side, x, y, 400, 800, 28f)!![1])
  }

  @Test fun `the way has room for any length, and tells the metres walked`() {
    val way = Way(100)
    for (i in 0..5000) way.add(i.toFloat(), 0f, 0f, i / 100f)
    assertTrue("${way.steps}", way.steps in 41..100)
    assertEquals(20f, way.walkedTo(2000f, 300f, 50f)!!, 1f)
    val back = Way(10_000) // in and out again, a little nearer to the wall on the way back
    for (i in 0..20_000 step 10) back.add(i.toFloat(), 0f, 0f, i / 100f)
    for (i in 20_000 downTo 0 step 10) back.add(i.toFloat(), 15f, 0f, 400 - i / 100f)
    assertEquals(50f, back.walkedTo(5000f, 200f, 0f)!!, 0.2f)
    way.clear()
    assertNull(way.walkedTo(0f, 0f, 0f))
    way.add(0f, 0f, 0f, 0f)
    way.add(5f, 0f, 0f, 0.05f)
    assertEquals(1, way.steps) // 10 cm at least
  }

  @Test fun `only a finger that neither moves nor stays is a tap`() {
    val taps = Taps(12f)
    fun tap(moves: List<Pair<Float, Float>>, ms: Long, second: Boolean = false): Pair<Float, Float>? {
      taps.down(100f, 100f, 1000)
      for ((x, y) in moves) taps.move(x, y)
      if (second) taps.cancel()
      return taps.up(1000 + ms)
    }
    assertEquals(100f to 100f, tap(listOf(108f to 104f), 200))
    assertNull(tap(listOf(120f to 100f, 100f to 100f), 200)) // turned, and back
    assertNull(tap(emptyList(), 900))
    assertNull(tap(emptyList(), 200, second = true)) // two fingers: zoom
    assertNull(taps.up(1100))
  }
}
