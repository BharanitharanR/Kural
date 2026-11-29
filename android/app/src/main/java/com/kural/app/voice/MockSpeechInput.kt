package com.kural.app.voice

/** Returns scripted utterances in order. For tests and offline demos. */
class MockSpeechInput(vararg utterances: String) : SpeechInput {
    private val queue = ArrayDeque(utterances.toList())

    override suspend fun listen(): String =
        queue.removeFirstOrNull() ?: throw SpeechUnavailableException("MockSpeechInput has no more utterances")
}
