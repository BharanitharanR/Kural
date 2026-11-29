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

    @Test fun naturalAnswersToShallICall() {
        val yes = listOf("கூப்பிடு", "kooppidu", "Kooppidunga.", "சரிங்க", "ஆமாங்க", "call pannunga", "ok, call pannu",
            "ஓகே", "haan ji", "theek hai, bulao", "yes please", "Go ahead!")
        yes.forEach { assertEquals(it, VoiceConfirmation.Answer.YES, VoiceConfirmation.interpret(it)) }
        val no = listOf("வேண்டாம்", "call pannadhe", "கூப்பிடாதே", "venaam", "don't call", "mat bulao")
        no.forEach { assertEquals(it, VoiceConfirmation.Answer.NO, VoiceConfirmation.interpret(it)) }
        assertEquals(VoiceConfirmation.Answer.UNCLEAR, VoiceConfirmation.interpret("fan eppo varum"))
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
