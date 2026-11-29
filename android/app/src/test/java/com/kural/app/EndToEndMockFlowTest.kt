package com.kural.app

import com.kural.app.contacts.ContactResolver
import com.kural.app.contacts.Relationship
import com.kural.app.contacts.RelationshipId
import com.kural.app.contacts.RelationshipStore
import com.kural.app.debug.TraceLog
import com.kural.app.debug.TraceStage
import com.kural.app.planner.ActionValidator
import com.kural.app.planner.MockPlanner
import com.kural.app.storage.InMemoryKeyValueStore
import com.kural.app.tools.CapturePhotoTool
import com.kural.app.tools.PhotoSession
import com.kural.app.tools.RunOutcome
import com.kural.app.tools.SendPhotoTool
import com.kural.app.tools.ShareTextTool
import kotlinx.coroutines.test.runTest
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

/** "Photo eduthu en paiyanukku anuppu" → capture_photo → send_photo → confirmation → shared. */
class EndToEndMockFlowTest {

    private class Rig(confirm: Boolean, demo: Boolean = false) {
        val store = RelationshipStore(InMemoryKeyValueStore()).apply {
            set(RelationshipId.SON, Relationship("Bharani", "+919876543210"))
        }
        val contacts = ContactResolver(store, { demo }, { "Demo contact" })
        val capturer = FakeCapturer()
        val sharer = FakeSharer()
        val gate = RecordingGate(confirm)
        val said = mutableListOf<String>()
        val trace = TraceLog()
        val session = PhotoSession()
        val engine = KuralEngine(
            planner = { MockPlanner() },
            validator = ActionValidator({ contacts.configuredIds() }),
            tools = listOf(CapturePhotoTool(capturer, session), SendPhotoTool(session, contacts, sharer), ShareTextTool(contacts, sharer)),
            gate = gate,
            trace = trace,
            say = { said += it },
        )
    }

    @Test fun photoToSonAsksThenShares() = runTest {
        val rig = Rig(confirm = true)
        val outcome = rig.engine.handle("Photo eduthu en paiyanukku anuppu")

        assertTrue((outcome as EngineOutcome.Ran).outcome is RunOutcome.Completed)
        assertEquals(1, rig.capturer.calls)
        val ask = rig.gate.requests.single()
        assertEquals("send_photo", ask.tool)
        assertEquals("Photo எடுத்துட்டேன். உங்க மகனுக்கு (Bharani) அனுப்பட்டுமா?", ask.message)
        assertEquals("Bharani", rig.sharer.photos.single().second.name)
        assertEquals(listOf("சரி. Photo எடுக்கிறேன்.", ask.message, "Bharani-க்கு அனுப்ப share திரை திறந்திருக்கேன். App-ஐ தேர்ந்தெடுங்க."), rig.said)

        val stages = rig.trace.entries.value.map { it.stage }
        assertEquals(TraceStage.USER_INPUT, stages.first())
        assertTrue(stages.containsAll(listOf(TraceStage.VALIDATED_PLAN, TraceStage.CONFIRMATION, TraceStage.TOOL_RESULT)))
        assertFalse("phone numbers are masked in the trace", rig.trace.entries.value.any { it.detail.contains("9876543210") })
    }

    @Test fun cancelSendsNothing() = runTest {
        val rig = Rig(confirm = false)
        val outcome = rig.engine.handle("Photo eduthu en paiyanukku anuppu")
        assertEquals("send_photo", ((outcome as EngineOutcome.Ran).outcome as RunOutcome.Cancelled).atTool)
        assertTrue(rig.sharer.photos.isEmpty())
    }

    @Test fun demoModeSharesOnlyToDemoRecipient() = runTest {
        val rig = Rig(confirm = true, demo = true)
        rig.engine.handle("Photo eduthu en paiyanukku anuppu")
        val to = rig.sharer.photos.single().second
        assertEquals("Demo contact", to.name)
        assertEquals(null, to.phone)
    }

    @Test fun unconfiguredRecipientIsRejectedBeforeCamera() = runTest {
        val rig = Rig(confirm = true)
        val outcome = rig.engine.handle("photo eduthu en ponnukku anuppu")
        assertTrue(outcome is EngineOutcome.Rejected)
        assertEquals(0, rig.capturer.calls)
    }
}
