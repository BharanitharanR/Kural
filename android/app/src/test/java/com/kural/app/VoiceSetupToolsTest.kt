package com.kural.app

import com.kural.app.contacts.Relationship
import com.kural.app.contacts.RelationshipId
import com.kural.app.contacts.RelationshipStore
import com.kural.app.planner.ActionValidator
import com.kural.app.planner.Plan
import com.kural.app.planner.PlannedAction
import com.kural.app.planner.ValidationResult
import com.kural.app.planner.ValidatedAction
import com.kural.app.storage.InMemoryKeyValueStore
import com.kural.app.storage.PreferencesStore
import com.kural.app.tools.ListContactsTool
import com.kural.app.tools.PhoneNumbers
import com.kural.app.tools.RemoveContactTool
import com.kural.app.tools.RunOutcome
import com.kural.app.tools.SaveContactTool
import com.kural.app.tools.SetSettingTool
import com.kural.app.tools.ToolResult
import com.kural.app.tools.ToolRouter
import kotlinx.coroutines.test.runTest
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class VoiceSetupToolsTest {
    private val store = RelationshipStore(InMemoryKeyValueStore())

    @Test fun phoneNumbersFromSpeech() {
        assertEquals("+919876543210", PhoneNumbers.normalize("98765 43210"))
        assertEquals("+919876543210", PhoneNumbers.normalize("+91 98765-43210"))
        assertEquals("+919876543210", PhoneNumbers.normalize("09876543210"))
        assertEquals("+14155550123", PhoneNumbers.normalize("+1 415 555 0123"))
        assertNull(PhoneNumbers.normalize("12345"))
        assertNull(PhoneNumbers.normalize("1234567890")) // not an Indian mobile prefix
        assertEquals("98765 43210", PhoneNumbers.spoken("+919876543210"))
    }

    @Test fun saveContactAsksThenSaves() = runTest {
        val gate = RecordingGate(true)
        val router = ToolRouter(listOf(SaveContactTool(store)), gate)
        val outcome = router.run(listOf(ValidatedAction("save_contact",
            mapOf("relationship" to "son", "name" to "Bharani", "phone" to "98765 43210"), true)))
        assertTrue(outcome is RunOutcome.Completed)
        assertEquals("உங்க மகன்: Bharani, நம்பர் 98765 43210. சேமிக்கட்டுமா?", gate.requests.single().message)
        assertEquals(Relationship("Bharani", "+919876543210"), store.get(RelationshipId.SON))
    }

    @Test fun saveContactNoMeansNothingSaved() = runTest {
        ToolRouter(listOf(SaveContactTool(store)), RecordingGate(false)).run(listOf(
            ValidatedAction("save_contact", mapOf("relationship" to "son", "name" to "Bharani"), true)))
        assertNull(store.get(RelationshipId.SON))
    }

    @Test fun unclearNumberIsAnErrorBeforeAsking() = runTest {
        val gate = RecordingGate(true)
        val outcome = ToolRouter(listOf(SaveContactTool(store)), gate).run(listOf(
            ValidatedAction("save_contact", mapOf("relationship" to "son", "name" to "B", "phone" to "98765"), true)))
        // A misheard number is reported before the user is asked anything.
        assertTrue(outcome is RunOutcome.Failed)
        assertTrue(gate.requests.isEmpty())
        assertNull(store.get(RelationshipId.SON))
    }

    @Test fun nameOnlyKeepsExistingNumber() = runTest {
        store.set(RelationshipId.SON, Relationship("Old", "+919876543210"))
        ToolRouter(listOf(SaveContactTool(store)), RecordingGate(true)).run(listOf(
            ValidatedAction("save_contact", mapOf("relationship" to "son", "name" to "Bharani"), true)))
        assertEquals(Relationship("Bharani", "+919876543210"), store.get(RelationshipId.SON))
    }

    @Test fun removeAndListContacts() = runTest {
        store.set(RelationshipId.MOTHER, Relationship("Lakshmi", "+919876543210"))
        val listed = ListContactsTool(store).execute(emptyMap()) as ToolResult.Success
        assertTrue(listed.message.contains("Lakshmi") && listed.message.contains("…10"))
        assertFalse("full number never read out", listed.message.contains("9876543210"))
        ToolRouter(listOf(RemoveContactTool(store)), RecordingGate(true)).run(listOf(
            ValidatedAction("remove_contact", mapOf("relationship" to "mother"), true)))
        assertNull(store.get(RelationshipId.MOTHER))
    }

    @Test fun validatorForVoiceSetup() {
        val v = ActionValidator({ emptySet() })
        fun check(vararg a: PlannedAction) = v.validate(Plan(a.toList(), ""))
        val ok = check(PlannedAction("save_contact", mapOf("relationship" to "brother", "name" to "Ravi")))
        assertTrue((ok as ValidationResult.Valid).actions.single().requiresConfirmation)
        assertTrue(check(PlannedAction("save_contact", mapOf("relationship" to "son", "name" to "B", "phone" to "9", "email" to "x"))) is ValidationResult.Invalid)
        assertTrue(check(PlannedAction("save_contact", mapOf("relationship" to "nephew", "name" to "B"))) is ValidationResult.Invalid)
        assertTrue(check(PlannedAction("set_setting", mapOf("setting" to "backend_url", "value" to "http://evil"))) is ValidationResult.Invalid)
        assertTrue(check(PlannedAction("set_setting", mapOf("setting" to "speak_replies", "value" to "off"))) is ValidationResult.Valid)
        // Demo mode can't be switched by voice: a misheard word turned it on during a live demo.
        assertTrue(check(PlannedAction("set_setting", mapOf("setting" to "demo_mode", "value" to "on"))) is ValidationResult.Invalid)
    }

    @Test fun setSettingByVoice() = runTest {
        val prefs = PreferencesStore(InMemoryKeyValueStore())
        var changed = 0
        ToolRouter(listOf(SetSettingTool(prefs) { changed++ }), RecordingGate(true)).run(listOf(
            ValidatedAction("set_setting", mapOf("setting" to "speak_replies", "value" to "off"), true)))
        assertTrue(!prefs.speakReplies)
        assertEquals(1, changed)
    }
}
