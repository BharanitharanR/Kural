package com.kural.app.voice

/**
 * Anything that turns the user's voice into text: Android's recogniser, Whisper, Wispr Flow
 * typing into the text box, a test script. Everything ends up as one String sent to the planner.
 */
interface SpeechInput {
    suspend fun listen(): String
}

class SpeechUnavailableException(message: String) : Exception(message)

/** Recognises "yes, send it" / "no" when Kural is waiting on a confirmation. */
object VoiceConfirmation {
    enum class Answer { YES, NO, UNCLEAR }

    private val YES = listOf(
        "anuppu", "anupu", "anupunga", "anuppunga", "அனுப்பு", "அனுப்புங்க", "send", "send it", "yes", "ok", "okay",
        "sari", "சரி", "aamaa", "aama", "ஆமா", "ஆமாம்", "haan", "ha", "bhejo", "bhej do", "हाँ", "भेजो",
        "save", "semi", "சேமி", "சேமிங்க", "correct", "seri",
    )
    private val NO = listOf(
        "cancel", "no", "vendam", "venda", "வேண்டாம்", "வேணாம்", "illa", "இல்ல", "stop", "nahi", "mat bhejo", "नहीं",
    )

    fun interpret(heard: String): Answer {
        val text = heard.lowercase().trim().trimEnd('.', '!', '?')
        val words = text.split(Regex("[\\s,]+"))
        // "No" wins over "yes" when both appear ("send panna vendam").
        if (NO.any { phrase -> matches(text, words, phrase) }) return Answer.NO
        if (YES.any { phrase -> matches(text, words, phrase) }) return Answer.YES
        return Answer.UNCLEAR
    }

    private fun matches(text: String, words: List<String>, phrase: String) =
        if (phrase.contains(' ')) text.contains(phrase) else words.contains(phrase)
}
