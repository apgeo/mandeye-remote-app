package io.github.apgeo.scannerlink

import android.os.SystemClock
import java.io.BufferedInputStream
import java.io.DataInputStream
import java.io.IOException

/** Where the scanner was in the last minutes: x, y, z in m, null while the calculation did not follow. Times are the phone's uptime in ms. */
class Here(private val nearMs: Long = 3000, private val keepMs: Long = 600_000) {
  private class Step(val at: Long, val place: List<Double>?)
  private val steps = ArrayDeque<Step>()

  /** @param at when it was measured, which can be long ago if this phone is slow */
  @Synchronized fun step(message: MapMessage, at: Long) {
    when (message) {
      is MapMessage.New -> steps.clear()
      is MapMessage.Pose -> {
        while (steps.isNotEmpty() && steps.last().at > at) steps.removeLast() // the estimate of the lidar's clock has become better
        if (steps.size >= 2 && steps[steps.size - 2].at > at - 250) steps.removeLast() // four in a second are enough
        steps.addLast(Step(at, if (message.status == FOLLOWING) message.pose.slice(12..14).map { it.toDouble() } else null))
        while (steps.first().at < at - keepMs) steps.removeFirst()
      }
      else -> {}
    }
  }

  @Synchronized fun clear() = steps.clear()
  /** null: not known, or not yet */
  @Synchronized fun at(time: Long): List<Double>? = steps.minByOrNull { kotlin.math.abs(it.at - time) }?.takeIf { kotlin.math.abs(it.at - time) < nearMs }?.place

  private companion object { const val FOLLOWING = 1 }
}

/**
 * The same for the way that the scanner sends. After a connection comes the way so far, a place for every second, and after a gap in the WiFi everything
 * that waited, so the moment when something arrives does not say when it was. The lidar's time does, and the fastest message says how far that is from the phone's.
 */
class HereFromScanner {
  private val here = Here(1500, 3_600_000)
  private var before = Long.MIN_VALUE
  private var came = 0L
  private var apart = Long.MAX_VALUE
  private var live = false // the places come as they are calculated, not the way so far or what has waited

  /** @param now uptime of the phone in ms */
  @Synchronized fun step(message: MapMessage, now: Long) {
    if (message is MapMessage.New || message is MapMessage.Pose && message.timeMs < before) clear() // the lidar's clock was set back
    if (message !is MapMessage.Pose) return
    if (before != Long.MIN_VALUE && message.timeMs - before in 1..999 && (now - came) * 2 >= message.timeMs - before) live = true
    before = message.timeMs
    came = now
    apart = minOf(apart, now - message.timeMs)
    here.step(message, message.timeMs)
  }

  @Synchronized fun clear() {
    here.clear()
    before = Long.MIN_VALUE
    apart = Long.MAX_VALUE
    live = false
  }

  @Synchronized fun at(time: Long): List<Double>? = if (live) here.at(time - apart) else null
}

/**
 * The way that the scanner calculates, without the map's points. Wanted during a recording, so that the map begins with it
 * and a mark gets its place whatever is on the screen. When the phone calculates itself, [Odometry] knows the place.
 */
object Whereabouts {
  private const val AGAIN_MS = 3000L
  private var run: Run? = null
  private val here = HereFromScanner()

  @Synchronized fun follow(on: Boolean) {
    if (on == (run != null)) return
    run?.end()
    run = if (on) Run().also { it.start() } else null
    here.clear()
  }

  /** @param time of the phone, in ms */
  fun place(time: Long): List<Double>? = (time - System.currentTimeMillis() + SystemClock.elapsedRealtime()).let { if (Odometry.here) Odometry.placed.at(it) else here.at(it) }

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
