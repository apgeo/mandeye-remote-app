package io.github.apgeo.scannerlink

import java.io.DataInputStream
import java.io.IOException
import java.net.URI
import java.nio.ByteBuffer
import java.nio.ByteOrder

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
