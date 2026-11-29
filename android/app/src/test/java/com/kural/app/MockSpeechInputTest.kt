package com.kural.app

import com.kural.app.voice.MockSpeechInput
import com.kural.app.voice.SpeechUnavailableException
import com.kural.app.voice.VoiceConfirmation
import com.kural.app.voice.VoiceConfirmation.Answer
import kotlinx.coroutines.test.runTest
import org.junit.Assert.assertEquals
import org.junit.Test

class MockSpeechInputTest {
    @Test fun returnsScriptInOrderThenFails() = runTest {
        val input = MockSpeechInput("Photo eduthu en paiyanukku anuppu", "anuppu")
        assertEquals("Photo eduthu en paiyanukku anuppu", input.listen())
        assertEquals("anuppu", input.listen())
        val failed = runCatching { input.listen() }.exceptionOrNull()
        assertEquals(SpeechUnavailableException::class, failed!!::class)
    }

    @Test fun voiceConfirmationWords() {
        assertEquals(Answer.YES, VoiceConfirmation.interpret("Anuppu"))
        assertEquals(Answer.YES, VoiceConfirmation.interpret("அனுப்பு"))
        assertEquals(Answer.YES, VoiceConfirmation.interpret("send it."))
        assertEquals(Answer.NO, VoiceConfirmation.interpret("Cancel"))
        assertEquals(Answer.NO, VoiceConfirmation.interpret("வேண்டாம்"))
        assertEquals(Answer.NO, VoiceConfirmation.interpret("anuppa vendam"))
        assertEquals(Answer.UNCLEAR, VoiceConfirmation.interpret("what is the weather"))
    }
}
