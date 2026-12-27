package io.github.apgeo.scannerlink

import java.io.BufferedReader

/** Reads server-sent events until the stream ends. */
class EventReader(private val input: BufferedReader) {
  fun forEach(handle: (kind: String, data: String) -> Unit) {
    var kind = "message"
    val data = StringBuilder()
    while (true) {
      val line = input.readLine() ?: return
      when {
        line.isEmpty() -> {
          if (data.isNotEmpty()) handle(kind, data.toString())
          kind = "message"
          data.setLength(0)
        }
        line.startsWith("event:") -> kind = line.substring(6).trim()
        line.startsWith("data:") -> {
          if (data.isNotEmpty()) data.append('\n')
          data.append(line.substring(5).removePrefix(" "))
        }
      }
    }
  }
}
