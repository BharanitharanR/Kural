package com.kural.app.live

/**
 * Current loudness of the user's voice (mic) and of Kural's voice (speaker), 0..1, for the home-screen waveform.
 * Written by the audio threads, read by the UI every frame. Display only; nothing else depends on it.
 */
object VoiceLevels {
    @Volatile var user = 0f
    @Volatile var kural = 0f

    /** Maps 16-bit RMS to 0..1: quiet room ~0, normal speech near the tablet ~0.4-0.8. */
    fun fromRms(rms: Double): Float = (rms / 5000.0).coerceIn(0.0, 1.0).toFloat()

    fun reset() {
        user = 0f
        kural = 0f
    }
}
