package io.github.apgeo.scannerlink

import org.junit.Assert.assertArrayEquals
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertThrows
import org.junit.Assert.assertTrue
import org.junit.Rule
import org.junit.Test
import org.junit.rules.TemporaryFolder
import java.io.File
import java.io.IOException
import java.io.InputStream
import kotlin.random.Random

class CopyTest {
  @get:Rule val dir = TemporaryFolder()

  /** A scanner whose link breaks after a number of bytes. */
  private class Scanner(val files: MutableMap<String, ByteArray>) : Source {
    var sent = 0L
    var cutAfter = Long.MAX_VALUE
    val asked = mutableListOf<Pair<String, Long>>()
    override fun list() = files.map { Item(it.key, it.value.size.toLong()) }
    override fun open(path: String, from: Long): InputStream {
      asked += path to from
      val all = files[path] ?: throw NotSent(404, "no file")
      var at = from.toInt()
      return object : InputStream() {
        override fun read() = throw IOException()
        override fun read(b: ByteArray, off: Int, len: Int): Int {
          if (sent >= cutAfter) throw IOException("link")
          val n = minOf(len, all.size - at, 1000)
          if (n <= 0) return -1
          all.copyInto(b, off, at, at + n)
          at += n
          sent += n
          return n
        }
      }
    }
  }

  private fun recording(seed: Int = 1) = Scanner(linkedMapOf(
    "continousScanning_0001/lidar0000.laz" to Random(seed).nextBytes(5000), "continousScanning_0001/imu0000.csv" to Random(2).nextBytes(100),
    "continousScanning_0001/lidar0001.laz" to ByteArray(0), "notes/continousScanning_0001_0000.txt" to "é".toByteArray()))
  private val root get() = File(dir.root, "copy")
  private val notes get() = File(dir.root, "log/a.log")
  private fun log() = CopyLog(notes).also { it.begin("page|1", "id", "Main passage") }
  private fun job(s: Source, log: CopyLog = log(), reserve: Long = 0, goOn: () -> Boolean = { true }) = CopyJob(s, Folder(root), log, reserve, goOn) {}
  private fun check(s: Scanner) {
    for ((path, bytes) in s.files) assertArrayEquals(path, bytes, File(root, path).readBytes())
    assertEquals(s.files.size, root.walk().count { it.isFile })
  }

  @Test fun `a text is stored whole or not at all, and again in place of the old one`() {
    val text = "Höhle\n".toByteArray()
    for (again in 1..2) Folder(root).store("log.txt", text)
    assertArrayEquals(text, File(root, "log.txt").readBytes())
    val real = Folder(root)
    val full = object : Place by real {
      override fun free() = 1000L
    }
    assertThrows(IOException::class.java) { full.store("full.txt", text) }
    val broken = object : Place by real {
      override fun append(id: String) = object : java.io.FilterOutputStream(real.append(id)) {
        override fun write(b: ByteArray) { out.write(b, 0, 3); throw IOException("gone") }
      }
    }
    assertThrows(IOException::class.java) { broken.store("broken.txt", text) }
    assertEquals(listOf("log.txt"), root.walk().filter { it.isFile }.map { it.name }.toList())
  }

  @Test fun `everything is copied, also after breaks at any place and with the app ended in between`() {
    for (cut in listOf(0L, 1000L, 4000L, 5000L, 5100L)) {
      dir.root.listFiles()!!.forEach { it.deleteRecursively() }
      val s = recording()
      s.cutAfter = cut
      assertThrows(IOException::class.java) { job(s).run() }
      assertTrue(root.walk().none { it.name == "lidar0000.laz" && it.length() < 5000 }) // unfinished ones are recognised by their name
      s.cutAfter = Long.MAX_VALUE
      val sent = s.sent
      val log = log()
      val j = job(s, log)
      assertTrue(j.run())
      check(s)
      assertEquals("only the rest is sent", 5102, sent.coerceAtLeast(0) + s.sent - sent)
      assertEquals(listOf(4, 5102L, true), listOf(j.filesDone, j.bytesDone, CopyLog(notes).complete))
    }
  }

  @Test fun `stopped and continued`() {
    val s = recording()
    var pieces = 0
    val j = job(s) { ++pieces < 4 }
    assertFalse(j.run())
    assertTrue(j.bytesDone in 1..4999)
    assertTrue(job(s).run())
    check(s)
    assertTrue(s.asked.any { it.second > 0 })
  }

  @Test fun `what was deleted on the phone is copied again, the rest is not`() {
    val s = recording()
    job(s).run()
    File(root, "continousScanning_0001/imu0000.csv").delete()
    s.asked.clear()
    assertTrue(job(s).run())
    assertEquals(listOf("continousScanning_0001/imu0000.csv" to 0L), s.asked)
    check(s)
  }

  @Test fun `another recording with the same names is never mixed in`() {
    val s = recording()
    s.cutAfter = 2000
    assertThrows(IOException::class.java) { job(s).run() }
    val other = recording()
    other.files["continousScanning_0001/lidar0000.laz"] = ByteArray(6000)
    assertTrue(assertThrows(CopyFailed::class.java) { job(other).run() }.message!!.contains("another recording"))
    assertTrue(other.asked.isEmpty())
  }

  @Test fun `no room, no files, no writing`() {
    assertTrue(assertThrows(CopyFailed::class.java) { job(recording(), reserve = Long.MAX_VALUE / 2).run() }.message!!.contains("room"))
    assertThrows(CopyFailed::class.java) { job(Scanner(mutableMapOf())).run() }
    root.writeText("a file where the folder should be")
    assertTrue(assertThrows(CopyFailed::class.java) { job(recording()).run() }.message!!.contains("could not store"))
  }

  @Test fun `delete leaves nothing`() {
    val s = recording()
    val log = log()
    job(s, log).run()
    val mine = File(root, "notes/mine.txt").also { it.writeText("of somebody else") }
    log.entries.values.forEach { Folder(root).delete(it.id) }
    Folder(root).tidy()
    assertEquals(listOf(root, mine.parentFile, mine), root.walk().toList())
    mine.delete()
    Folder(root).tidy()
    assertFalse(root.exists())
    assertTrue(log.forget() && CopyLog(notes).head.isEmpty())
  }

  @Test fun `files deleted with another app are noticed`() {
    val s = recording()
    job(s).run()
    assertEquals(4, CopyLog(notes).present(Folder(root).sizes()).size)
    File(root, "continousScanning_0001/imu0000.csv").delete()
    File(root, "continousScanning_0001/lidar0000.laz").writeText("short")
    assertEquals(2, CopyLog(notes).present(Folder(root).sizes()).size)
  }

  @Test fun `two surveys with the same name and minute get two folders`() {
    assertEquals("Hall", CopyLog.freeTitle(notes.parentFile!!, "Hall"))
    CopyLog(notes).begin("a", "id", "Hall")
    assertEquals("hall (2)", CopyLog.freeTitle(notes.parentFile!!, "hall"))
    CopyLog(File(notes.parentFile, "b.log")).begin("b", "id", "Hall (2)")
    assertEquals("Hall (3)", CopyLog.freeTitle(notes.parentFile!!, "Hall"))
    assertEquals("Hall 1", CopyLog.freeTitle(notes.parentFile!!, "Hall 1"))
  }

  @Test fun `waiting has an end, counted from the last answer`() {
    val p = Patience(1000)
    assertFalse(p.over(5000))
    assertFalse(p.over(5999))
    assertTrue(p.over(6000))
    p.answered()
    assertFalse(p.over(9000))
  }

  @Test fun `names for folders`() {
    assertEquals("Höhle 1_2 _", CopyJob.folderName(" Höhle 1/2 :"))
    assertEquals("Survey", CopyJob.folderName(" .. "))
    assertEquals("_.._x", CopyJob.folderName("/../x"))
    assertEquals(80, CopyJob.folderName("x".repeat(200)).length)
  }
}
