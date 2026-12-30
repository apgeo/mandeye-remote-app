package io.github.apgeo.scannerlink

import org.junit.Assert.assertArrayEquals
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test
import kotlin.math.abs
import kotlin.math.atan2
import kotlin.math.cos
import kotlin.math.sin

/** The same cases as in app/src/live/arrowhead.test.ts */
class ArrowheadTest {
  /** First rolled about its forward axis, then its front lifted, then turned to the left; in degrees */
  private fun pose(turn: Double, lift: Double, roll: Double = 0.0): FloatArray {
    val (t, l, r) = listOf(turn, lift, roll).map { Math.toRadians(it) }
    return listOf(cos(t) * cos(l), sin(t) * cos(l), sin(l), 0.0, -sin(t) * cos(r) + cos(t) * sin(l) * sin(r), cos(t) * cos(r) + sin(t) * sin(l) * sin(r), -cos(l) * sin(r), 0.0,
      -sin(t) * sin(r) - cos(t) * sin(l) * cos(r), cos(t) * sin(r) - sin(t) * sin(l) * cos(r), cos(l) * cos(r), 0.0, 1.0, 2.0, 3.0, 1.0).map { it.toFloat() }.toFloatArray()
  }

  private fun near(heading: FloatArray, degrees: Double, by: Double) {
    val found = Math.toDegrees(atan2(heading[1], heading[0]).toDouble())
    assertTrue("$found is not near $degrees", abs((found - degrees + 540) % 360 - 180) <= by)
  }

  @Test fun `heading, also tilted, looking steeply up or down, and upside down`() {
    for (turn in listOf(0.0, 40.0, -130.0)) {
      for (lift in listOf(0.0, 30.0, -45.0, 70.0, 85.0, 89.9, -70.0, -89.9)) near(heading(pose(turn, lift), null), turn, 1.0)
      for (roll in listOf(30.0, 90.0, -90.0, 180.0)) near(heading(pose(turn, 0.0, roll), null), turn, 1.0)
    }
    assertArrayEquals(floatArrayOf(1f, 0f), heading(FloatArray(16), null), 0f)
  }

  @Test fun `heading does not jump while the scanner sways at the top`() {
    var last = heading(pose(20.0, 0.0), null)
    for (i in 0 until 100) {
      last = heading(pose(20.0, 90 + 6 * sin(i.toDouble()), 6 * cos(1.7 * i)), last)
      near(last, 20.0, 15.0)
    }
    for (lift in 100..180) last = heading(pose(20.0, lift.toDouble()), last)
    near(last, 200.0, 1.0)
  }

  @Test fun `after a switch of the view the arrow does not keep the side of the other one`() {
    val kept = Heading()
    near(kept.of(pose(0.0, 0.0), false), 0.0, 1.0)
    near(kept.of(pose(170.0, 85.0), true), 170.0, 1.0)
    near(kept.of(pose(0.0, 85.0), false), 0.0, 1.0)
    near(kept.of(pose(0.0, 100.0), false), 0.0, 1.0) // in the same view it does
    kept.forget()
    near(kept.of(pose(0.0, 100.0), false), 180.0, 1.0)
  }

  @Test fun `the arrowhead has the same numbers as in the browser, and is never only a line`() {
    val all = arrowhead(floatArrayOf(0.6f, 0.8f), 30f, 25f, 20f)
    assertEquals(24, all.size)
    assertArrayEquals(floatArrayOf(-11.05f, 19.89f, -8.44f, -20.78f), all.copyOfRange(0, 4), 0.006f)
    assertArrayEquals(floatArrayOf(-7.86f, 13.79f, -6.06f, -14.18f), all.copyOfRange(12, 16), 0.006f)
    for (height in listOf(-89f, -20f, 0f, 10f, 60f, 89f)) for (turn in 0 until 360 step 30) {
      val inner = arrowhead(floatArrayOf(1f, 0f), turn.toFloat(), height, 20f).drop(12)
      for (k in 0..1) inner.filterIndexed { i, _ -> i % 2 == k }.let { assertTrue("$turn $height $it", it.max() - it.min() > 17) }
    }
  }
}
