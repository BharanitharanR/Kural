package com.kural.app.voice

import android.content.Context
import android.speech.tts.TextToSpeech
import java.util.Locale

/** Reads Kural's replies aloud when the device has a voice for the language; silent otherwise. */
class Speaker(context: Context) {
    private var ready = false
    private val tts = TextToSpeech(context.applicationContext) { status -> ready = status == TextToSpeech.SUCCESS }

    fun speak(text: String) {
        if (!ready) return
        val tamil = text.any { it in '஀'..'௿' }
        val locale = if (tamil) Locale("ta", "IN") else Locale("en", "IN")
        val result = tts.setLanguage(locale)
        if (result == TextToSpeech.LANG_MISSING_DATA || result == TextToSpeech.LANG_NOT_SUPPORTED) {
            if (tamil) return // don't read Tamil with an English voice
            tts.language = Locale.US
        }
        tts.speak(text, TextToSpeech.QUEUE_FLUSH, null, "kural")
    }

    fun stop() { if (ready) tts.stop() }

    fun shutdown() = tts.shutdown()
}
