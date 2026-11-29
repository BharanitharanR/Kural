package com.kural.app

import com.kural.app.live.BargeInGate
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

class BargeInGateTest {
    /** 100 ms of 16 kHz PCM16 at a constant amplitude. */
    private fun chunk(amplitude: Int): ByteArray = ByteArray(3200).also { b ->
        for (i in 0 until 1600) {
            val s = if (i % 2 == 0) amplitude else -amplitude
            b[2 * i] = (s and 0xFF).toByte()
            b[2 * i + 1] = (s shr 8).toByte()
        }
    }

    @Test fun rmsOfConstantAmplitude() {
        assertEquals(3000.0, BargeInGate.rms(chunk(3000)), 0.5)
        assertEquals(0.0, BargeInGate.rms(ByteArray(0)), 0.0)
    }

    @Test fun everythingPassesWhenKuralIsQuiet() {
        val gate = BargeInGate()
        assertEquals(1, gate.accept(chunk(100), speaking = false).size)
    }

    @Test fun echoWhileSpeakingIsHeldBack() {
        val gate = BargeInGate()
        repeat(20) { assertTrue(gate.accept(chunk(1200), speaking = true).isEmpty()) }
        assertEquals(1200, gate.takePeak())
    }

    @Test fun userTalkingOverKuralOpensTheGateWithoutLosingTheFirstWord() {
        val gate = BargeInGate()
        assertTrue(gate.accept(chunk(1000), speaking = true).isEmpty())
        assertTrue(gate.accept(chunk(4000), speaking = true).isEmpty())   // one loud chunk: maybe a bang
        val opened = gate.accept(chunk(4000), speaking = true)            // two in a row: someone is talking
        assertEquals(2, opened.size)
        assertEquals(1, gate.accept(chunk(800), speaking = true).size)    // stays open while Kural stops
        assertEquals(1, gate.accept(chunk(800), speaking = false).size)
        assertTrue(gate.accept(chunk(800), speaking = true).isEmpty())    // next reply: closed again
    }

    @Test fun aSingleLoudBlipDoesNotInterrupt() {
        val gate = BargeInGate()
        assertTrue(gate.accept(chunk(5000), speaking = true).isEmpty())
        assertTrue(gate.accept(chunk(500), speaking = true).isEmpty())
        assertTrue(gate.accept(chunk(5000), speaking = true).isEmpty())
    }
}
