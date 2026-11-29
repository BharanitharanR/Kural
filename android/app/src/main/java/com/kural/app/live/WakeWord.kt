package com.kural.app.live

/**
 * Wake-word matching on Gemini's transcript of what the user said. Fire tablets have no on-device speech
 * recogniser, so the tablet only detects *that* someone is speaking (see [SpeechStartDetector]); the words come
 * from Gemini Live, and Kural stays silent unless they contain the wake word.
 */
object WakeWord {
    const val DEFAULT = "Kural"

    /** How "Kural" tends to come back from speech-to-text, in Tamil and Latin script. */
    private val KURAL_FORMS = setOf("kural", "குரல்", "குரலே", "kurale", "coral", "kurel", "kuraal", "qural", "korel", "kurral", "kural.")

    fun variants(word: String): Set<String> {
        val base = word.trim().lowercase()
        if (base.isEmpty()) return KURAL_FORMS
        return if (base in KURAL_FORMS || base.endsWith(" kural")) KURAL_FORMS + base else setOf(base)
    }

    fun matches(transcript: String, word: String): Boolean {
        val text = transcript.lowercase()
        val tokens = text.split(Regex("[\\s,.!?।\"'“”‘’:;-]+")).filter { it.isNotEmpty() }
        return variants(word).any { v ->
            text.contains(v) || (v.length >= 4 && !v.contains(' ') && tokens.any { t -> t.length >= 4 && editDistance(t, v) <= 1 })
        }
    }

    private fun editDistance(a: String, b: String): Int {
        val d = IntArray(b.length + 1) { it }
        for (i in 1..a.length) {
            var prev = d[0]
            d[0] = i
            for (j in 1..b.length) {
                val cur = d[j]
                d[j] = minOf(d[j] + 1, d[j - 1] + 1, prev + if (a[i - 1] == b[j - 1]) 0 else 1)
                prev = cur
            }
        }
        return d[b.length]
    }
}

/**
 * Notices that someone has started speaking near the tablet (2 chunks of 100 ms in a row above [threshold] RMS) and
 * keeps the audio from just before that moment, so the start of "Kural, …" is not lost while a session connects.
 */
class SpeechStartDetector(private val threshold: Double = 1500.0, private val preRollChunks: Int = 10) {
    private val ring = ArrayDeque<ByteArray>()
    private val captured = mutableListOf<ByteArray>()
    private var loud = 0
    var triggered = false
        private set

    /** Feed one mic chunk; returns true exactly once, when speech starts. */
    @Synchronized
    fun feed(chunk: ByteArray): Boolean {
        if (triggered) {
            captured += chunk
            if (captured.size > MAX_CAPTURE) captured.removeAt(0)
            return false
        }
        ring.addLast(chunk)
        if (ring.size > preRollChunks) ring.removeFirst()
        loud = if (BargeInGate.rms(chunk) >= threshold) loud + 1 else 0
        if (loud >= 2) {
            triggered = true
            captured += ring
            ring.clear()
            return true
        }
        return false
    }

    /** Everything heard from just before the speech started until now; resets the detector. */
    @Synchronized
    fun takeAudio(): List<ByteArray> = captured.toList().also { reset() }

    @Synchronized
    fun reset() {
        captured.clear()
        ring.clear()
        loud = 0
        triggered = false
    }

    private companion object { const val MAX_CAPTURE = 150 } // 15 s
}

/** Listens on the tablet's own mic while no voice session is open; calls [onSpeech] when someone starts talking. */
class WakeListener(private val onSpeech: () -> Unit) {
    private val detector = SpeechStartDetector()
    private var mic: MicStreamer? = null
    val active: Boolean get() = mic != null

    fun start() {
        if (mic != null) return
        detector.reset()
        mic = MicStreamer { chunk, length -> if (detector.feed(chunk.copyOf(length))) onSpeech() }.also { it.start() }
    }

    /** Stops the mic and hands over the audio since just before the speech, for the voice session to send first. */
    fun takeOver(): List<ByteArray> {
        mic?.stop()
        mic = null
        return detector.takeAudio()
    }

    fun stop() {
        mic?.stop()
        mic = null
        detector.reset()
    }
}
