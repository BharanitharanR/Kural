package com.kural.app

import com.kural.app.live.SpeechStartDetector
import com.kural.app.live.WakeWord
import com.kural.app.planner.ActionValidator
import com.kural.app.planner.Plan
import com.kural.app.planner.PlannedAction
import com.kural.app.planner.ValidationResult
import com.kural.app.storage.InMemoryKeyValueStore
import com.kural.app.storage.PreferencesStore
import com.kural.app.tools.SetWakeWordTool
import com.kural.app.tools.ToolRouter
import kotlinx.coroutines.test.runTest
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class WakeWordTest {
    private fun chunk(amplitude: Int) = ByteArray(3200).also { b ->
        for (i in 0 until 1600) { val v = if (i % 2 == 0) amplitude else -amplitude; b[2 * i] = (v and 0xFF).toByte(); b[2 * i + 1] = (v shr 8).toByte() }
    }

    @Test fun kuralIsRecognisedInEitherScriptAndCommonMishearings() {
        listOf("Kural, current illa", "குரல் photo எடு", "hey coral open youtube", "Kurel, tell my son", "kural.")
            .forEach { assertTrue(it, WakeWord.matches(it, "Kural")) }
        listOf("current illa", "the cultural program", "kuzhaai odanjiduchu").forEach { assertFalse(it, WakeWord.matches(it, "Kural")) }
    }

    @Test fun customWakeWord() {
        assertTrue(WakeWord.matches("அம்மா, fan work aagala", "அம்மா"))
        assertTrue(WakeWord.matches("hey buddy, open maps", "hey buddy"))
        assertFalse(WakeWord.matches("Kural, open maps", "Buddy"))
    }

    @Test fun speechStartKeepsTheWordsBeforeIt() {
        val d = SpeechStartDetector(threshold = 1500.0, preRollChunks = 3)
        repeat(5) { assertFalse(d.feed(chunk(100))) }       // quiet room
        assertFalse(d.feed(chunk(3000)))                    // one loud chunk is not enough
        assertTrue(d.feed(chunk(3000)))                     // speech started
        assertFalse(d.feed(chunk(2000)))                    // keeps recording while the session connects
        val audio = d.takeAudio()
        assertEquals(4, audio.size)                         // 1 quiet + 2 loud (pre-roll of 3) + 1 after
        assertFalse(d.triggered)
    }

    @Test fun wakeWordIsChangedByVoiceAfterConfirming() = runTest {
        val prefs = PreferencesStore(InMemoryKeyValueStore())
        assertEquals("Kural", prefs.wakeWord)
        val valid = ActionValidator({ emptySet() }).validate(
            Plan(listOf(PlannedAction("set_wake_word", mapOf("word" to "‘அம்மா’"))), ""),
        ) as ValidationResult.Valid
        assertTrue(valid.actions.single().requiresConfirmation)

        val no = RecordingGate(false)
        ToolRouter(listOf(SetWakeWordTool(prefs) {}), no).run(valid.actions)
        assertEquals("Kural", prefs.wakeWord)
        assertTrue(no.requests.single().message.contains("அம்மா"))

        ToolRouter(listOf(SetWakeWordTool(prefs) {}), RecordingGate(true)).run(valid.actions)
        assertEquals("அம்மா", prefs.wakeWord)

        val off = ActionValidator({ emptySet() }).validate(
            Plan(listOf(PlannedAction("set_setting", mapOf("setting" to "wake_word", "value" to "off"))), ""),
        ) as ValidationResult.Valid
        ToolRouter(listOf(com.kural.app.tools.SetSettingTool(prefs) {}), RecordingGate(true)).run(off.actions)
        assertFalse(prefs.wakeWordEnabled)
    }
}

class MuteTest {
    @Test fun muteByVoiceIsConfirmedAndStored() = kotlinx.coroutines.test.runTest {
        val prefs = PreferencesStore(InMemoryKeyValueStore())
        org.junit.Assert.assertFalse(prefs.muted)
        val valid = ActionValidator({ emptySet() }).validate(
            Plan(listOf(PlannedAction("set_setting", mapOf("setting" to "mute", "value" to "on"))), ""),
        ) as ValidationResult.Valid
        org.junit.Assert.assertTrue(valid.actions.single().requiresConfirmation)
        var changed = 0
        val out = ToolRouter(listOf(com.kural.app.tools.SetSettingTool(prefs) { changed++ }), RecordingGate(true)).run(valid.actions)
        org.junit.Assert.assertTrue(prefs.muted)
        org.junit.Assert.assertEquals(1, changed)
        val said = ((out as com.kural.app.tools.RunOutcome.Completed).results.single().second as com.kural.app.tools.ToolResult.Success).message
        org.junit.Assert.assertTrue(said.contains("mute"))
    }
}
