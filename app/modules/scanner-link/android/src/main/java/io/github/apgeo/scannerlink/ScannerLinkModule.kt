package io.github.apgeo.scannerlink

import android.content.Context
import android.content.Intent
import android.media.RingtoneManager
import androidx.core.content.ContextCompat
import androidx.core.view.WindowInsetsCompat
import androidx.core.view.WindowInsetsControllerCompat
import expo.modules.kotlin.exception.CodedException
import expo.modules.kotlin.exception.Exceptions
import expo.modules.kotlin.functions.Queues
import expo.modules.kotlin.Promise
import expo.modules.kotlin.modules.Module
import expo.modules.kotlin.modules.ModuleDefinition

/** JavaScript side of [LinkService]. */
class ScannerLinkModule : Module() {
  private var picking: Pair<String, Promise>? = null // a sound of the phone, for this group or message

  private fun stopVoice() = MediaFiles.stopVoice().also { Announcer.voiceNote() }?.let { (bytes, seconds) -> mapOf("bytes" to bytes.toDouble(), "seconds" to seconds) }

  private val context: Context get() = appContext.reactContext ?: throw Exceptions.ReactContextLost()

  /** In a thread of its own, because commands wait for each other, and must not wait for a large picture or a slow link. */
  private fun aside(promise: Promise, work: () -> Any) {
    Thread({
      try {
        promise.resolve(work())
      } catch (e: Throwable) { // also when there is not enough memory
        promise.reject("ERR_MEDIA", e.message ?: "It did not work", e)
      }
    }, "media").start()
  }

  override fun definition() = ModuleDefinition {
    Name("ScannerLink")
    Events("onLink", "onStatus", "onOdometryEvent", "onTrial", "onCopy", "onInsisting")

    OnCreate {
      Announcer.prepare(context)
      Odometry.prepare(context)
      Link.listener = { event, value -> sendEvent(event, mapOf("value" to value)) }
    }
    OnDestroy {
      Whereabouts.follow(false)
      Link.listener = null
    }

    /** What is known right now, for a screen that has just opened. */
    Function("snapshot") { mapOf("link" to Link.state, "status" to Link.status, "ageMs" to Link.statusAgeMs.toDouble()) }

    Function("start") { target: String ->
      Link.leave(Target.parse(target))
      ContextCompat.startForegroundService(context, Intent(context, LinkService::class.java).putExtra(LinkService.TARGET, target))
    }

    /** Ask Android once more for the scanner's WiFi. */
    Function("again") {
      ContextCompat.startForegroundService(context, Intent(context, LinkService::class.java).putExtra(LinkService.AGAIN, true))
    }

    Function("stop") {
      context.getSharedPreferences(LinkService.PREFS, Context.MODE_PRIVATE).edit().clear().apply()
      context.stopService(Intent(context, LinkService::class.java))
    }

    /** The map without the bars of Android. A swipe from the edge shows them for a moment. */
    AsyncFunction("wholeScreen") { on: Boolean ->
      val window = appContext.currentActivity?.window ?: return@AsyncFunction
      WindowInsetsControllerCompat(window, window.decorView).run {
        systemBarsBehavior = WindowInsetsControllerCompat.BEHAVIOR_SHOW_TRANSIENT_BARS_BY_SWIPE
        if (on) hide(WindowInsetsCompat.Type.systemBars()) else show(WindowInsetsCompat.Type.systemBars())
      }
    }.runOnQueue(Queues.MAIN)

    // Copies of recordings on this phone. page: how the app knows a survey, see book.ts
    Function("copyState") { page: String -> Copier.state(context, page) }
    Function("startCopy") { page: String, survey: String, title: String, waitMinutes: Int ->
      try {
        Copier.start(context, page, survey, title, waitMinutes)
      } catch (e: IllegalStateException) {
        throw CodedException("ERR_COPY", e.message ?: "Not possible now", e)
      }
    }
    Function("stopCopy") { Copier.stop() }
    AsyncFunction("deleteCopy") { page: String -> Copier.delete(context, page) }

    /** A log as a file in Download/MANDEYE. @return where it is */
    AsyncFunction("saveText") { name: String, text: String, promise: Promise -> aside(promise) { Copier.saveText(context, name, text) } }

    Function("followWay") { on: Boolean -> Whereabouts.follow(on) }
    Function("placeAt") { time: Double -> Whereabouts.place(time.toLong()) }

    // The way and the map, calculated on this phone. Texts are JSON, see src/odometry.ts.
    Function("odometry") { Odometry.state() }
    Function("odometrySettings") { mapOf("changes" to Odometry.changes(), "all" to Odometry.settings.toString()) }
    Function("changeOdometry") { changes: String ->
      try {
        Odometry.change(changes)
      } catch (e: IllegalArgumentException) {
        throw CodedException("ERR_SETTINGS", e.message ?: "Wrong settings", e)
      }
    }
    Function("odometryBeforeStart") { open: Boolean -> Odometry.beforeStart(open) }
    Function("odometryMaps") { Odometry.maps() }
    Function("odometryForgetMap") { survey: String -> Odometry.forgetMap(survey) }
    Function("odometryContinue") { survey: String? -> Odometry.continueMap(survey) }
    Function("odometryLoop") { what: Int -> Odometry.loop(what) }
    AsyncFunction("odometryMoved") { places: String -> Odometry.moved(places) }
    Function("odometryDroppedRead") { Odometry.droppedRead() }
    Function("odometryEvents") { Odometry.events() }
    Function("odometryRecording") { survey: String -> Odometry.recording(survey) }
    Function("trial") { TrialService.state(context) }
    Function("startTrial") {
      // Both would be too slow, and the way of the recording would suffer.
      if (Odometry.recordingRuns) throw CodedException("ERR_BUSY", "A recording is running. Do the trial afterwards.", null)
      ContextCompat.startForegroundService(context, Intent(context, TrialService::class.java).putExtra(TrialService.CHANGES, Odometry.changes()))
    }
    Function("stopTrial") { TrialService.stop() }

    View(LiveView::class) {
      Events("onInfo", "onPicture", "onDrawn", "onPick")
      Prop("pointsPerSecond") { view: LiveView, value: Int -> view.pointsPerSecond = value }
      Prop("seconds") { view: LiveView, value: Float -> view.setSeconds(value) }
      Prop("source") { view: LiveView, value: String -> view.setSource(value) }
      Prop("mapNumber") { view: LiveView, value: Int -> view.setMapNumber(value) }
      Prop("from") { view: LiveView, value: String -> view.setFrom(value) }
      Prop("marks") { view: LiveView, value: List<List<Double>> -> view.setMarks(value) }
      Prop("pictureNumber") { view: LiveView, value: Int -> view.setPictureNumber(value) }
      Prop("limits") { view: LiveView, value: Map<String, Double> -> view.setLimits(value) }
      Prop("measuring") { view: LiveView, value: Boolean -> view.setMeasuring(value) }
      Prop("measured") { view: LiveView, value: List<List<Double>> -> view.setMeasured(value) }
      Prop("followNumber") { view: LiveView, _: Int -> view.follow() }
    }

    // Pictures and voice notes of the marks, see src/mediaFiles.ts
    AsyncFunction("keepPicture") { name: String, from: String, side: Int, promise: Promise ->
      aside(promise) { MediaFiles.keepPicture(context, name, from, side).toDouble() }
    }
    Function("startVoice") { name: String ->
      MediaFiles.startVoice(context, name)
      Announcer.voiceNote()
    }
    Function("stopVoice") { stopVoice() }

    // The sounds of the warnings, see src/sounds.ts
    Function("sounds") { Announcer.settings() }
    Function("changeSounds") { changes: String -> Announcer.change(changes) }
    Function("trySound") { place: String -> Announcer.tryOut(place) }
    Function("quiet") { Announcer.quiet() }
    Function("touched") { Announcer.touched() }
    Function("unheard") { Announcer.unheard }
    Function("insisting") { Announcer.insisting }
    Function("soundsMoved") { Announcer.moved }
    Function("soundsMovedRead") { Announcer.movedRead() }
    Function("startOwnSound") { place: String ->
      MediaFiles.startVoice(context, Announcer.file(SoundSettings.fileName(place, SoundSettings.OWN)), SoundSettings.OWN_MOST_MS.toInt())
      Announcer.voiceNote()
    }
    AsyncFunction("pickSound") { place: String, promise: Promise ->
      SoundSettings.fileName(place, SoundSettings.PHONE) // is it one?
      picking?.second?.resolve(null)
      picking = place to promise
      try {
        appContext.throwingActivity.startActivityForResult(Intent(RingtoneManager.ACTION_RINGTONE_PICKER).putExtra(RingtoneManager.EXTRA_RINGTONE_TYPE, RingtoneManager.TYPE_ALL)
          .putExtra(RingtoneManager.EXTRA_RINGTONE_SHOW_DEFAULT, false).putExtra(RingtoneManager.EXTRA_RINGTONE_SHOW_SILENT, false), PICK_SOUND)
      } catch (e: android.content.ActivityNotFoundException) {
        picking = null
        promise.reject("ERR_SOUND", "This phone offers no list of its sounds.", e)
      }
    }
    OnActivityResult { _, (request, _, data) ->
      if (request != PICK_SOUND) return@OnActivityResult
      val (place, promise) = picking ?: return@OnActivityResult
      picking = null
      @Suppress("DEPRECATION")
      val sound = data?.getParcelableExtra<android.net.Uri>(RingtoneManager.EXTRA_RINGTONE_PICKED_URI) ?: return@OnActivityResult promise.resolve(null)
      aside(promise) {
        Announcer.keepPhoneSound(place, sound)
        RingtoneManager.getRingtone(context, sound)?.getTitle(context) ?: "Sound of the phone"
      }
    }
    Function("mediaUri") { name: String -> MediaFiles.file(context, name).takeIf { it.exists() }?.let { android.net.Uri.fromFile(it).toString() } }
    Function("playVoice") { name: String -> MediaFiles.play(context, name) }
    Function("silence") { MediaFiles.silence() }
    AsyncFunction("removeMedia") { name: String -> MediaFiles.file(context, name).delete(); Unit }
    AsyncFunction("removeAllMedia") { prefix: String -> MediaFiles.removeAll(context, prefix) }
    AsyncFunction("sendMedia") { path: String, name: String, promise: Promise ->
      aside(promise) {
        val file = MediaFiles.file(context, name)
        val (code, text) = if (file.exists()) Link.send(path, file) else 400 to """{"message":"The file is not on this phone any more."}"""
        mapOf("code" to code, "body" to text)
      }
    }

    AsyncFunction("request") { method: String, path: String, body: String? ->
      try {
        val (code, text) = Link.request(method, path, body)
        mapOf("code" to code, "body" to text)
      } catch (e: java.io.IOException) {
        throw CodedException("ERR_LINK", e.message ?: "No connection to the scanner", e)
      }
    }
  }

  private companion object {
    const val PICK_SOUND = 4711
  }
}
