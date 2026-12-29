package io.github.apgeo.scannerlink

/** The calculation in C++, see `odometry/jni/jni.cpp`. Texts are JSON in UTF-8. Wrong settings throw IllegalArgumentException. */
object Native {
  /** Only built for 64 bit processors. Other phones can still show the map of the scanner. */
  val available: Boolean by lazy {
    try {
      System.loadLibrary("mandeyeodometry")
      true
    } catch (_: UnsatisfiedLinkError) {
      false
    }
  }

  /** All settings, with these changes. */
  external fun settings(changes: ByteArray): ByteArray
  external fun finestThinning(changes: ByteArray): Double

  external fun create(changes: ByteArray): Long
  external fun destroy(handle: Long)
  external fun add(handle: Long, message: ByteArray, waiting: Double)
  external fun scanner(handle: Long, message: ByteArray)
  external fun heat(handle: Long, status: Int)
  /** @param what as `Live::Loop`: 0 look whether this place was mapped before, 1 the same for the start, 2 straighten, 3 undo that */
  external fun loop(handle: Long, what: Int)
  /** What [kept] gave for another recording, before the first chunk: the way goes on in that map once it is recognised. */
  external fun earlier(handle: Long, map: ByteArray)
  /** The map in a compact form; empty: none yet. */
  external fun kept(handle: Long): ByteArray
  /** @param places JSON: [[ns of the lidar's clock, x, y, z], ...]  @return where they are now: [[x, y, z], ...] */
  external fun moved(handle: Long, places: ByteArray): ByteArray
  /** As [MapMessage] reads them. After straightening the whole map comes again, beginning with "MPX1". */
  external fun messages(handle: Long): ByteArray
  external fun events(handle: Long): ByteArray
  external fun numbers(handle: Long): ByteArray

  external fun trialCreate(changes: ByteArray): Long
  external fun trialDestroy(handle: Long)
  external fun trialPrepare(handle: Long, threads: Int)
  external fun trialProgress(handle: Long): Float
  external fun trialStop(handle: Long)
  external fun trialRace(handle: Long, preset: ByteArray, seconds: Double): ByteArray
  /** As [trialRace], with many points that thinning cannot make fewer. Makes the chamber first, see [trialProgress]. */
  external fun trialChamber(handle: Long, preset: ByteArray, seconds: Double, threads: Int): ByteArray
  external fun trialPace(handle: Long, preset: ByteArray, seconds: Double, heat: Int): ByteArray
  external fun trialTotal(handle: Long): ByteArray
}
