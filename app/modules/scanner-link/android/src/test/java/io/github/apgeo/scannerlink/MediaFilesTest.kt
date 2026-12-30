package io.github.apgeo.scannerlink

import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

class MediaFilesTest {
  @Test fun picturesAreReadInAboutTheWantedSize() {
    for ((longest, side, expected) in listOf(Triple(4000, 2560, 1), Triple(5120, 2560, 2), Triple(12000, 2560, 4), Triple(800, 2560, 1), Triple(8160, 1280, 4), Triple(8160, 4096, 2), Triple(16320, 4096, 4))) {
      val got = MediaFiles.sample(longest, side)
      assertEquals("$longest to $side", expected, got)
      assertTrue(got == 1 || longest / got >= side * 0.9)
    }
  }
}
