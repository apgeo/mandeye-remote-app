package io.github.apgeo.scannerlink

import android.os.SystemClock
import java.io.BufferedInputStream
import java.io.DataInputStream
import java.io.IOException

/** The newest place, x, y, z in m, as long as it is fresh and the calculation follows. */
class Here(private val freshMs: Long = 3000) {
  private var place: List<Double>? = null
  private var at = 0L

  @Synchronized fun step(message: MapMessage, now: Long) {
    when (message) {
      is MapMessage.New -> place = null
      is MapMessage.Pose -> {
        place = if (message.status == FOLLOWING) message.pose.slice(12..14).map { it.toDouble() } else null
        at = now
      }
      else -> {}
    }
  }

  @Synchronized fun clear() { place = null }
  @Synchronized fun now(now: Long) = if (now - at < freshMs) place else null

  private companion object { const val FOLLOWING = 1 }
}

/**
 * The way that the scanner calculates, without the map's points. Wanted during a recording, so that the map begins with it
 * and a mark gets its place whatever is on the screen. When the phone calculates itself, [Odometry] knows the place.
 */
object Whereabouts {
  private const val AGAIN_MS = 3000L
  private var run: Run? = null
  private val here = Here()

  @Synchronized fun follow(on: Boolean) {
    if (on == (run != null)) return
    run?.end()
    run = if (on) Run().also { it.start() } else null
    here.clear()
  }

  fun place(): List<Double>? = if (Odometry.here) Odometry.place() else here.now(SystemClock.elapsedRealtime())

  private class Run : Thread("whereabouts") {
    @Volatile private var running = true
    @Volatile private var connection: java.net.HttpURLConnection? = null

    init { isDaemon = true }

    fun end() {
      running = false
      interrupt()
      connection?.let { c -> Thread { c.disconnect() }.start() } // not on the main thread
    }

    override fun run() {
      while (running) {
        try {
          if (!Odometry.here) follow()
        } catch (_: IOException) {
          // no link, or older software: again below
        } catch (e: RuntimeException) { // one that leaves the thread would end the app
          android.util.Log.w("Whereabouts", "$e")
        } finally {
          connection?.disconnect()
        }
        try {
          sleep(AGAIN_MS)
        } catch (_: InterruptedException) {
          return
        }
      }
    }

    private fun follow() {
      val target = Link.target ?: return
      val c = Link.open(target.copy(url = LiveMessage.address(target.url)), "GET", "/v1/map?large=1&points=0", 6000)
      connection = c
      if (c.responseCode != 200) return
      val input = DataInputStream(BufferedInputStream(c.inputStream))
      while (running && !Odometry.here) {
        val message = MapMessage.read(input)
        if (running) here.step(message, SystemClock.elapsedRealtime())
      }
    }
  }
}
