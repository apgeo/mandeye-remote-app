package io.github.apgeo.scannerlink

import java.io.DataInputStream
import java.io.IOException
import java.nio.ByteBuffer
import java.nio.ByteOrder

/** Reading the endless answers of the live service; `mandeye_gateway/chunks.py` describes the format. Has no Android parts. */
object Messages {
  private const val MAX_BYTES = 4_000_000

  /** The last message of this kind among several, with its head. */
  fun last(all: ByteArray, kind: String): ByteArray? {
    var found: ByteArray? = null
    var at = 0
    while (at + 8 <= all.size) {
      val end = at + 8 + number(all, at + 4)
      if (end !in at + 8..all.size) break
      if (String(all, at, 4, Charsets.US_ASCII) == kind) found = all.copyOfRange(at, end)
      at = end
    }
    return found
  }

  /** One message with its head, whatever its kind. */
  fun read(input: DataInputStream): ByteArray {
    val head = ByteArray(8)
    input.readFully(head)
    val size = number(head, 4)
    if (size !in 0..MAX_BYTES) throw IOException("Wrong size: $size")
    val all = head.copyOf(8 + size)
    input.readFully(all, 8, size)
    return all
  }

  fun kind(message: ByteArray) = String(message, 0, 4, Charsets.US_ASCII)
  fun number(message: ByteArray, at: Int) = ByteBuffer.wrap(message).order(ByteOrder.LITTLE_ENDIAN).getInt(at)
  fun long(message: ByteArray, at: Int) = ByteBuffer.wrap(message).order(ByteOrder.LITTLE_ENDIAN).getLong(at)

  /** Where the messages of a block begin, one after the other. */
  private fun heads(block: ByteArray) = generateSequence(0) { it + 8 + number(block, it + 4).coerceAtLeast(0) }.takeWhile { it in 0..block.size - 8 }

  /** The last "MPS1" in a block: the map has only one in 2 to the power of this of its points left. 0: none in it */
  fun step(block: ByteArray) = heads(block).lastOrNull { block[it + 2] == 'S'.code.toByte() && number(block, it + 4) == 4 }?.let { number(block, it + 8) } ?: 0

  /** A block without the points that the map no longer has, as the views do it */
  fun thin(block: ByteArray, step: Int): ByteArray {
    val out = ByteBuffer.wrap(ByteArray(block.size)).order(ByteOrder.LITTLE_ENDIAN)
    val b = ByteBuffer.wrap(block).order(ByteOrder.LITTLE_ENDIAN)
    for (at in heads(block)) {
      val end = minOf(block.size, at + 8 + b.getInt(at + 4))
      val far = block[at + 2] == 'M'.code.toByte() && block[at + 3] == '2'.code.toByte()
      val first = if (block[at + 2] != 'M'.code.toByte()) end else if (far) at + 20 else at + 8
      val begun = out.position()
      out.put(block, at, first - at)
      for (p in first..end - 8 step 8) {
        fun at(k: Int) = b.getShort(p + 2 * k) + if (far) b.getInt(at + 8 + 4 * k) else 0
        if (rank(at(0), at(1), at(2)) < 256 shr step) out.putLong(b.getLong(p))
      }
      out.putInt(begun + 4, out.position() - begun - 8)
    }
    return block.takeIf { out.position() == it.size } ?: out.array().copyOf(out.position())
  }
}

private const val CHUNK_HEAD = 56

/** A message that waits for its calculation. */
class Arrived(val message: ByteArray, val clock: LidarClock, private val lidarMs: Long) {
  /** When it was measured, in time of the phone. */
  fun measured(now: Long) = clock.at(lidarMs, now)
}

/** Finds out from which moment the messages are. Only for those that [ChunkPlace] accepts. */
class Arrivals {
  private var clock = LidarClock()
  private var run = 0
  private var last = 0L

  fun arrived(message: ByteArray, now: Long): Arrived {
    if (Messages.kind(message) == "MLC1") {
      val newRun = Messages.number(message, 8)
      val jumped = Messages.number(message, 24) ushr 16 != 0
      if (newRun != run || jumped) clock = LidarClock() // what waits already keeps the old one
      run = newRun
      last = Messages.long(message, 16) / 1_000_000
      clock.arrived(last, now)
    }
    return Arrived(message, clock, last)
  }
}

/** What has arrived and is not calculated yet. */
class Waiting(private val mostBytes: Int, private val most: () -> Int) {
  private val all = ArrayDeque<Arrived>()
  private var bytes = 0L
  val size @Synchronized get() = all.size

  /** Waits while there is no room; the scanner keeps the rest meanwhile. */
  @Synchronized fun put(a: Arrived) {
    while (all.isNotEmpty() && (all.size >= most() || bytes + a.message.size > mostBytes)) (this as Object).wait()
    all.addLast(a)
    bytes += a.message.size
    (this as Object).notifyAll()
  }

  /** @return the next one, or null after `waitMs` without one */
  @Synchronized fun take(waitMs: Long): Arrived? {
    if (all.isEmpty()) (this as Object).wait(waitMs)
    val a = all.removeFirstOrNull() ?: return null
    bytes -= a.message.size
    (this as Object).notifyAll()
    return a
  }

  /** [take] returns, also without anything. */
  @Synchronized fun wake() = (this as Object).notifyAll()

  @Synchronized fun clear() {
    all.clear()
    bytes = 0
    (this as Object).notifyAll()
  }
}

/** Knows where to go on after a lost link, so that a WiFi gap leaves no gap in the way. */
class ChunkPlace {
  private var run = 0
  private var next = -1L

  fun path(thin: Double, samples: Int) = "/v1/chunks?thin=$thin&samples=$samples" + if (next < 0) "" else "&run=${run.toUInt()}&from=$next"

  /** @return whether to use the message: false for one that was there before, or of a kind not known here */
  fun accept(message: ByteArray): Boolean = when (Messages.kind(message)) {
    "MLC1" -> message.size >= CHUNK_HEAD && take(Messages.number(message, 8), Messages.number(message, 12).toUInt().toLong(), 0)
    "MLG1" -> message.size >= 20 && take(Messages.number(message, 8), Messages.number(message, 16).toUInt().toLong(), 1)
    else -> false
  }

  private fun take(newRun: Int, number: Long, gone: Int): Boolean {
    if (newRun == run && number < next) return false
    if (gone == 1 && next < 0) return false // before we came
    run = newRun
    next = number + 1
    return true
  }
}

/**
 * What the calculation has given since it began, so that a screen opened later sees the whole map. Screens read it from
 * any thread, each at its own pace.
 */
class Kept {
  private val blocks = ArrayList<ByteArray>()
  var number = 0
    private set
  private var map = 0

  /** @return what [add] needs from now on, so that a calculation that is just ending adds nothing more */
  @Synchronized fun clear(): Int {
    map++
    return empty()
  }

  private fun empty(): Int {
    blocks.clear()
    number++
    (this as Object).notifyAll()
    return number
  }

  @Synchronized fun add(to: Int, block: ByteArray) {
    if (block.isEmpty() || to != number) return
    blocks += block
    val step = Messages.step(block)
    if (step > 0) blocks.replaceAll { Messages.thin(it, step) } // or a long map would fill the memory with points that nobody sees
    (this as Object).notifyAll()
  }

  /** Like [add] for a block that contains everything so far anew, of the same map. @return see [clear] */
  @Synchronized fun replace(to: Int, block: ByteArray): Int {
    if (to != number) return to
    empty()
    add(number, block)
    return number
  }

  inner class Reader {
    private var at = 0
    private var of = -1
    /** Which map the last block is of. It stays the same when all of the map is sent anew. */
    var map = 0
      private set

    /** @return the next block, or null after `waitMs` without one */
    fun next(waitMs: Long): ByteArray? = synchronized(this@Kept) {
      if (of == number && at == blocks.size) (this@Kept as Object).wait(waitMs)
      if (of != number) {
        of = number
        at = 0
      }
      map = this@Kept.map
      blocks.getOrNull(at)?.also { at++ }
    }
  }
}
