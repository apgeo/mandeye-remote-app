package io.github.apgeo.scannerlink

import java.io.DataInputStream
import java.io.IOException
import java.net.URI
import java.nio.ByteBuffer
import java.nio.ByteOrder

/** What the scanner sends about its way and map; `mandeye_gateway/track.py` describes the format. */
sealed class MapMessage {
  /** Everything so far is void. @param map its number, if the scanner tells it: the same one after a lost link  @param points how many it has already */
  data class New(val map: Long?, val points: Int = 0) : MapMessage()

  /** Only one in 2 to the power of [step] points is left, see [rank]. */
  class Thin(val step: Int) : MapMessage()

  /** @param pose column by column, 4x4  @param status 0 waiting, 1 following, 2 poor view, 3 lost  @param timeMs of the lidar */
  class Pose(val status: Int, val breaks: Int, val pose: FloatArray, val walked: Float, val timeMs: Long) : MapMessage()

  /** @param place in cm, from where they are counted */
  class Points(val points: ByteBuffer, val place: IntArray) : MapMessage() {
    val count get() = points.capacity() / LiveMessage.POINT_BYTES
  }

  companion object {
    fun read(input: DataInputStream): MapMessage {
      val head = ByteArray(8)
      input.readFully(head)
      val size = ByteBuffer.wrap(head).order(ByteOrder.LITTLE_ENDIAN).getInt(4)
      if (size !in 0..4_000_000) throw IOException("Wrong size: $size")
      val body = ByteArray(size)
      input.readFully(body)
      val b = ByteBuffer.wrap(body).order(ByteOrder.LITTLE_ENDIAN)
      return when (val kind = String(head, 0, 4, Charsets.US_ASCII)) {
        "MPX1" -> New(null)
        "MPM1", "MPM2" -> {
          val head = if (kind == "MPM1") 0 else 12
          if (size < head || (size - head) % LiveMessage.POINT_BYTES != 0) throw IOException("Wrong size: $size")
          Points(ByteBuffer.wrap(body, head, size - head).slice(), if (head == 0) IntArray(3) else IntArray(3) { b.getInt(4 * it) })
        }
        "MPX2" -> {
          if (size != 8) throw IOException("Wrong size: $size")
          New(b.getInt(0).toLong() and 0xFFFFFFFF, b.getInt(4))
        }
        "MPS1" -> {
          if (size != 4) throw IOException("Wrong size: $size")
          Thin(b.getInt(0).also { if (it !in 0..8) throw IOException("Wrong step: $it") })
        }
        "MPP1" -> {
          if (size != 48) throw IOException("Wrong size: $size")
          val v = FloatArray(8) { b.getFloat(16 + 4 * it) }
          val (x, y, z) = v.slice(3..5)
          val w = v[6]
          Pose(b.getInt(8), b.getInt(12), floatArrayOf(
            1 - 2 * (y * y + z * z), 2 * (x * y + z * w), 2 * (x * z - y * w), 0f,
            2 * (x * y - z * w), 1 - 2 * (x * x + z * z), 2 * (y * z + x * w), 0f,
            2 * (x * z + y * w), 2 * (y * z - x * w), 1 - 2 * (x * x + y * y), 0f,
            v[0], v[1], v[2], 1f), v[7], b.getLong(0) / 1_000_000)
        }
        else -> throw IOException("Unknown message $kind")
      }
    }
  }
}

/** One picture of the live view as sent by `mandeye_gateway/live.py`, which describes the format. */
class LiveMessage(val count: Int, val lidar: Int, val missed: Int, val gravity: FloatArray, val points: ByteBuffer) {
  companion object {
    const val POINT_BYTES = 8
    private const val HEAD_BYTES = 28
    private const val MAX_POINTS = 100_000

    fun read(input: DataInputStream): LiveMessage {
      val bytes = ByteArray(HEAD_BYTES)
      input.readFully(bytes)
      val head = ByteBuffer.wrap(bytes).order(ByteOrder.LITTLE_ENDIAN)
      if (String(bytes, 0, 4, Charsets.US_ASCII) != "MPC1") throw IOException("Not a live picture")
      val count = head.getInt(4)
      if (count !in 0..MAX_POINTS) throw IOException("Wrong number of points: $count")
      val points = ByteArray(count * POINT_BYTES)
      input.readFully(points)
      return LiveMessage(count, head.get(16).toInt(), head.getShort(18).toInt() and 0xFFFF,
        FloatArray(3) { head.getShort(20 + 2 * it) / 1000f },
        ByteBuffer.allocateDirect(points.size).order(ByteOrder.nativeOrder()).put(points).apply { flip() })
    }

    /** The live view is served on the port after the gateway's. */
    fun address(url: String): String = URI(url).let { "${it.scheme}://${it.host}:${(if (it.port < 0) 80 else it.port) + 1}" }

    /**
     * Rotation (column by column, 4x4) that turns the lidar's points so that up is up. The accelerometer of a scanner
     * at rest points upwards. Forward stays as near to the lidar's forward (x) as possible.
     */
    fun level(gravity: FloatArray): FloatArray {
      val (gx, gy, gz) = gravity
      val length = Math.sqrt((gx * gx + gy * gy + gz * gz).toDouble()).toFloat()
      if (length < 0.3f) return floatArrayOf(1f, 0f, 0f, 0f, 0f, 1f, 0f, 0f, 0f, 0f, 1f, 0f, 0f, 0f, 0f, 1f)
      val up = floatArrayOf(gx / length, gy / length, gz / length)
      // shortest turn from "up" to z; for an upside-down scanner any half turn, here about x
      if (up[2] < -0.9999f) return floatArrayOf(1f, 0f, 0f, 0f, 0f, -1f, 0f, 0f, 0f, 0f, -1f, 0f, 0f, 0f, 0f, 1f)
      val (x, y, z) = up
      val k = 1 / (1 + z)
      return floatArrayOf(
        1 - k * x * x, -k * x * y, x, 0f,
        -k * x * y, 1 - k * y * y, y, 0f,
        -x, -y, z, 0f,
        0f, 0f, 0f, 1f,
      )
    }
  }
}
