package io.github.apgeo.scannerlink

import org.json.JSONObject

/** One change to the phone's notifications. */
sealed class Notice {
  abstract val key: String

  /** atRisk: it is urgent and concerns a recording, also one that has just broken off. sinceS: how long it has been so already */
  data class Show(override val key: String, val title: String, val text: String, val urgent: Boolean, val code: String = key, val atRisk: Boolean = false,
    val sinceS: Double = 0.0) : Notice()

  data class Remove(override val key: String) : Notice()
}

/**
 * Decides which notifications to show. Has no Android parts and no clock of its own, so it can be checked on a PC.
 *
 * An alert is announced once, when it appears. A lost link says nothing about the recording, so it is never reported as
 * "stopped", and only a link lost for a while during a recording is announced.
 *
 * @param busy whether a recording ran when the scanner was last heard
 * @param lostTold whether the lost link was announced for it already, before Android ended the app
 */
class AlertPolicy(@Volatile var linkLostAfterMs: Long, private var busy: Boolean = false, lostTold: Boolean = false) {
  private val shown = if (busy && lostTold) mutableSetOf(LINK_LOST) else mutableSetOf()
  private val urgent = mutableSetOf<String>() // of those, the ones that were critical
  private var lostSince: Long? = null

  /** Whether a recording runs, or has broken off and the scanner is not well again. */
  var isAtRisk = busy
    private set

  /** What the permanent notification says. */
  var summary = "Connecting"
    private set

  val isBusy get() = busy
  val isLostTold get() = LINK_LOST in shown

  fun onStatus(status: JSONObject): List<Notice> {
    val out = mutableListOf<Notice>()
    lostSince = null
    if (shown.remove(LINK_LOST)) out += Notice.Remove(LINK_LOST)
    val state = status.optString("state")
    busy = state in BUSY || !status.isNull("recording") // an error may come in the middle of one
    val atRisk = busy || isAtRisk
    isAtRisk = busy || isAtRisk && state != "idle"
    val alerts = status.optJSONArray("alerts")
    val present = mutableSetOf<String>()
    var worst = ""
    for (i in 0 until (alerts?.length() ?: 0)) {
      val alert = alerts!!.optJSONObject(i) ?: continue
      val code = alert.optString("code")
      // A restart of the scanner clears nothing here: the same alert may come back and is then announced again.
      val key = if (alert.isNull("lidar")) code else code + ":" + alert.optString("lidar")
      val critical = alert.optString("severity") == "critical"
      val text = alert.optString("message", code)
      present += key
      if (worst.isEmpty() || critical) worst = text
      val first = code != "limited_status" && shown.add(key)
      val worse = critical && urgent.add(key)
      if (first || worse) {
        out += Notice.Show(key, if (critical) "Scanner: check now" else "Scanner: warning", text, critical, code, critical && atRisk, alert.optDouble("since_s", 0.0))
      }
    }
    for (key in shown - present) {
      shown -= key
      urgent -= key
      out += Notice.Remove(key)
    }
    summary = (LABELS[state] ?: state) + if (worst.isEmpty()) "" else ". $worst"
    return out
  }

  /** Call when the link breaks and then regularly until it is back. */
  fun onLost(now: Long): List<Notice> {
    val since = lostSince ?: now.also { lostSince = it }
    summary = if (busy) "Link lost. The recording continues on the scanner." else "Link lost"
    if (busy && now - since >= linkLostAfterMs && shown.add(LINK_LOST)) {
      return listOf(Notice.Show(LINK_LOST, "No contact with the scanner",
        "The recording should be going on, but it cannot be checked. Go closer, or look at the scanner.", true, atRisk = true))
    }
    return emptyList()
  }

  companion object {
    const val LINK_LOST = "link_lost"
    val BUSY = setOf("waking", "recording", "saving", "still_countdown", "still_recording")
    val LABELS = mapOf(
      "starting" to "Scanner is starting", "idle" to "Ready", "waking" to "Waking the lidar", "recording" to "Recording", "saving" to "Saving",
      "still_countdown" to "Still scan: hold still", "still_recording" to "Still scan running",
      "lidar_error" to "Lidar error", "storage_error" to "Disk error", "offline" to "Recording program does not answer",
    )
  }
}
