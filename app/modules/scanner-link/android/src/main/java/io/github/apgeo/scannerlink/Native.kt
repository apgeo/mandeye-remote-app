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
  /** As [MapMessage] reads them. */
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
