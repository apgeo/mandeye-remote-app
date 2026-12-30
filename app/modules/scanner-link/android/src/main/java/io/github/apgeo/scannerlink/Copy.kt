package io.github.apgeo.scannerlink

import java.io.File
import java.io.FileOutputStream
import java.io.IOException
import java.io.InputStream
import java.io.OutputStream

data class Item(val path: String, val bytes: Long)

/** The scanner answered, but not with what was asked for. */
class NotSent(val code: Int, message: String) : Exception(message)

/** Trying again would not help. */
class CopyFailed(message: String) : Exception(message)

interface Source {
  fun list(): List<Item>
  fun open(path: String, from: Long): InputStream
}

/** Where the copies go. A file is known by the text that [create] returned. */
interface Place {
  fun free(): Long
  fun create(path: String): String
  /** -1: it is gone */
  fun size(id: String): Long
  fun append(id: String): OutputStream
  fun finish(id: String)
  fun delete(id: String)
  /** Finished files that are really there, with their length; -1: not known */
  fun sizes(): Map<String, Long>
  /** Removes folders in which nothing is left. */
  fun tidy()
}

/** Writes one whole file. If that fails, nothing of it stays. */
internal fun Place.store(path: String, bytes: ByteArray) {
  if (free() < bytes.size + 10_000_000L) throw IOException("Not enough room on the phone.")
  val id = create(path)
  try {
    append(id).use { it.write(bytes) }
    finish(id)
  } catch (e: Exception) {
    delete(id)
    throw e
  }
}

internal fun removeEmpty(folder: File) = folder.walkBottomUp().filter { it.isDirectory }.forEach { it.delete() } // fails when something is in it

/** A plain folder. Unfinished files end in .part */
class Folder(private val root: File) : Place {
  override fun free() = generateSequence(root) { it.parentFile }.first { it.exists() }.usableSpace
  override fun create(path: String): String {
    val file = File(root, path)
    if (file.parentFile?.isDirectory != true && file.parentFile?.mkdirs() != true) throw IOException("no folder")
    file.delete()
    FileOutputStream(part(file.path)).close()
    return file.path
  }
  override fun size(id: String) = File(id).let { if (it.exists()) it.length() else part(id).let { p -> if (p.exists()) p.length() else -1 } }
  override fun append(id: String): OutputStream = FileOutputStream(part(id), true)
  override fun finish(id: String) {
    if (!File(id).exists() && !part(id).renameTo(File(id))) throw IOException("cannot rename")
  }
  override fun delete(id: String) {
    File(id).delete()
    part(id).delete()
  }
  override fun sizes() = root.walk().filter { it.isFile && !it.name.endsWith(".part") }.associate { it.path to it.length() }
  override fun tidy() = removeEmpty(root)
  private fun part(id: String) = File("$id.part")
}

/** What has been copied already, one line for each step, so that a copy goes on even after the app was ended. */
class CopyLog(private val file: File) {
  class Entry(val bytes: Long, val id: String, var done: Boolean = false)

  /** page, survey, title */
  var head: List<String> = emptyList()
    private set
  val entries = LinkedHashMap<String, Entry>()
  var total = 0L
    private set
  var files = 0
    private set
  var complete = false
    private set

  init {
    if (file.exists()) file.forEachLine { line ->
      val v = line.split('\t')
      when {
        v[0] == "head" && v.size == 4 -> head = v.drop(1)
        v[0] == "total" && v.size == 3 -> { files = v[1].toIntOrNull() ?: 0; total = v[2].toLongOrNull() ?: 0 }
        v[0] == "file" && v.size == 4 -> entries[v[1]] = Entry(v[2].toLongOrNull() ?: -1, v[3])
        v[0] == "done" && v.size == 2 -> entries[v[1]]?.done = true
        v[0] == "complete" -> complete = true
      }
    }
  }

  private fun add(vararg values: String) = file.appendText(values.joinToString("\t") { it.replace(Regex("[\t\r\n]"), " ") } + "\n")

  fun begin(page: String, survey: String, title: String) {
    if (head.isNotEmpty()) return
    file.parentFile?.mkdirs()
    head = listOf(page, survey, title)
    add("head", page, survey, title)
  }

  fun expect(items: List<Item>) {
    if (files == items.size && total == items.sumOf { it.bytes }) return
    files = items.size
    total = items.sumOf { it.bytes }
    add("total", "$files", "$total")
  }

  fun created(item: Item, id: String) = Entry(item.bytes, id).also {
    entries[item.path] = it
    add("file", item.path, "${item.bytes}", id)
  }

  fun done(path: String) {
    entries.getValue(path).done = true
    add("done", path)
  }

  fun finished() {
    complete = true
    add("complete")
  }

  /** The files that are still on the phone as they were copied. */
  fun present(sizes: Map<String, Long>) = entries.values.filter { e -> e.done && sizes[e.id].let { it == e.bytes || it == -1L } }

  fun forget() = file.delete()

  companion object {
    /** Two surveys may have the same name and minute, and the same numbers of files. Each needs a folder of its own. */
    fun freeTitle(logs: File, title: String): String {
      val used = logs.listFiles().orEmpty().mapNotNull { CopyLog(it).head.getOrNull(2)?.lowercase() }
      return generateSequence(1) { it + 1 }.map { if (it == 1) title else "$title ($it)" }.first { it.lowercase() !in used }
    }
  }
}

/** Ends waiting for a scanner that does not answer any more, because waiting costs battery. */
class Patience(private val limitMs: Long) {
  private var since = -1L
  fun answered() { since = -1 }
  fun over(now: Long): Boolean {
    if (since < 0) since = now
    return now - since >= limitMs
  }
}

/** Copies the files of one survey and goes on where it stopped. The files of the scanner are only read. */
class CopyJob(private val source: Source, private val place: Place, private val log: CopyLog, private val reserve: Long,
  private val goOn: () -> Boolean, private val progress: () -> Unit) {
  @Volatile var bytesDone = log.entries.values.filter { it.done }.sumOf { it.bytes }
    private set
  @Volatile var filesDone = log.entries.values.count { it.done }
    private set
  private var looked = false

  /** @return false when it was stopped. IOException: the link broke, call it again */
  fun run(): Boolean {
    val items = source.list()
    if (items.isEmpty()) throw CopyFailed("The scanner has no files of this recording.")
    // Folders are numbered on every stick alike, so the same names can be another recording. Never mix two.
    if (items.any { i -> i.path.endsWith(".laz") && log.entries[i.path].let { it != null && it.bytes != i.bytes } })
      throw CopyFailed("The stick now holds another recording in the same folder.")
    log.expect(items)
    if (!looked) log.entries.forEach { (_, e) -> if (e.done && place.size(e.id) != e.bytes) e.done = false } // deleted on the phone meanwhile
    looked = true
    val open = items.filter { i -> log.entries[i.path]?.let { it.done && it.bytes == i.bytes } != true }
    bytesDone = log.total - open.sumOf { it.bytes }
    filesDone = items.size - open.size
    val free = place.free()
    if (free - reserve < log.total - bytesDone) throw CopyFailed("Not enough room on the phone: ${mb(log.total - bytesDone)} needed, ${mb(free)} free.")
    for (item in open) {
      if (!goOn()) return false
      val before = bytesDone
      try {
        if (!copy(item)) return false
      } catch (e: Exception) {
        bytesDone = before
        throw e
      }
      bytesDone = before + item.bytes
      filesDone++
      progress()
    }
    log.finished()
    return true
  }

  private fun copy(item: Item): Boolean {
    var entry = log.entries[item.path]
    var at = if (entry != null && entry.bytes == item.bytes) place.size(entry.id) else -1
    if (entry == null || at < 0 || at > item.bytes) {
      onPhone { entry?.let { place.delete(it.id) }; entry = log.created(item, place.create(item.path)) }
      at = 0
    }
    val id = entry!!.id
    bytesDone += at
    if (at < item.bytes) source.open(item.path, at).use { from ->
      val out = onPhone { place.append(id) }
      try {
        val piece = ByteArray(128 * 1024)
        while (at < item.bytes) {
          if (!goOn()) return false
          val n = from.read(piece, 0, minOf(piece.size.toLong(), item.bytes - at).toInt())
          if (n < 0) throw IOException("cut off")
          onPhone { out.write(piece, 0, n) }
          at += n
          bytesDone += n
          progress()
        }
      } finally {
        onPhone { out.close() }
      }
    }
    onPhone { place.finish(id); log.done(item.path) }
    return true
  }

  private fun <T> onPhone(block: () -> T): T = try {
    block()
  } catch (e: IOException) {
    throw CopyFailed("The phone could not store the files (${e.message}).")
  }

  companion object {
    fun mb(bytes: Long) = if (bytes >= 1_000_000_000) "%.1f GB".format(java.util.Locale.US, bytes / 1e9) else "${bytes / 1_000_000} MB"

    /** A name that every file system takes. */
    fun folderName(title: String) = title.replace(Regex("[^\\p{L}\\p{N} ._()-]"), "_").replace(Regex(" +"), " ").trim(' ', '.').take(80).trim(' ', '.').ifEmpty { "Survey" }
  }
}
