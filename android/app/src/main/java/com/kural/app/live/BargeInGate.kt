package com.kural.app.live

import kotlin.math.sqrt

/**
 * Lets the user interrupt Kural. While the tablet is speaking, its own voice leaks back into the mic
 * (echo cancelling removes most of it, but not all on every tablet). So during playback only clearly
 * louder sound, i.e. someone talking close to the tablet, is sent to Gemini: [needed] chunks in a row at or above
 * [threshold] RMS open the gate, and the chunks that opened it are sent too so the first word isn't lost.
 * Gemini then stops talking (it sends "interrupted") and the tablet drops the rest of the reply.
 * When the tablet is not speaking, everything goes through, as before.
 */
class BargeInGate(
    private val threshold: Double = DEFAULT_THRESHOLD,
    private val needed: Int = 2,
) {
    private var loudRun = 0
    private var open = false
    private val pending = ArrayDeque<ByteArray>()

    /** Loudest chunk heard while the tablet was speaking, for tuning [threshold] (shown in the Debug trace). */
    @Volatile var peakWhileSpeaking = 0
        private set

    /** Returns the chunks to send to Gemini now (possibly none). [chunk] must not be reused by the caller. */
    fun accept(chunk: ByteArray, speaking: Boolean): List<ByteArray> {
        if (!speaking) {
            open = false
            loudRun = 0
            pending.clear()
            return listOf(chunk)
        }
        if (open) return listOf(chunk)
        val level = rms(chunk)
        if (level > peakWhileSpeaking) peakWhileSpeaking = level.toInt()
        if (level >= threshold) {
            loudRun++
            pending.addLast(chunk)
            if (loudRun >= needed) {
                open = true
                return pending.toList().also { pending.clear() }
            }
        } else {
            loudRun = 0
            pending.clear()
        }
        return emptyList()
    }

    fun takePeak(): Int = peakWhileSpeaking.also { peakWhileSpeaking = 0 }

    companion object {
        /** 16-bit RMS. Speech close to a tablet is usually well above this; echo after cancelling usually below. */
        const val DEFAULT_THRESHOLD = 2500.0

        /** Root-mean-square level of little-endian 16-bit PCM. */
        fun rms(pcm: ByteArray): Double {
            val samples = pcm.size / 2
            if (samples == 0) return 0.0
            var sum = 0.0
            for (i in 0 until samples) {
                val s = ((pcm[2 * i + 1].toInt() shl 8) or (pcm[2 * i].toInt() and 0xFF)).toShort().toDouble()
                sum += s * s
            }
            return sqrt(sum / samples)
        }
    }
}
