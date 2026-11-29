package com.kural.app

import com.kural.app.contacts.ContactResolver
import com.kural.app.contacts.Relationship
import com.kural.app.contacts.RelationshipId
import com.kural.app.contacts.RelationshipStore
import com.kural.app.debug.TraceLog
import com.kural.app.live.AudioIo
import com.kural.app.live.LiveConnection
import com.kural.app.live.LiveEvent
import com.kural.app.live.LiveFunctionCall
import com.kural.app.live.LiveHost
import com.kural.app.live.LiveState
import com.kural.app.live.LiveToken
import com.kural.app.live.LiveVoiceController
import com.kural.app.planner.ActionValidator
import com.kural.app.planner.MockPlanner
import com.kural.app.planner.Plan
import com.kural.app.storage.InMemoryKeyValueStore
import com.kural.app.tools.CapturePhotoTool
import com.kural.app.tools.ConfirmationGate
import com.kural.app.tools.PhotoSession
import com.kural.app.tools.SendPhotoTool
import com.kural.app.voice.VoiceConfirmation
import kotlinx.coroutines.CompletableDeferred
import kotlinx.coroutines.ExperimentalCoroutinesApi
import kotlinx.coroutines.launch
import kotlinx.coroutines.test.TestScope
import kotlinx.coroutines.test.runCurrent
import kotlinx.coroutines.test.runTest
import org.json.JSONObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

@OptIn(ExperimentalCoroutinesApi::class)
class LiveVoiceControllerTest {

    private class FakeConnection : LiveConnection {
        val sent = mutableListOf<String>()
        var setup: String? = null
        override fun connect(setupJson: String) { setup = setupJson }
        override fun send(json: String): Boolean { sent += json; return true }
        override fun close() {}
    }

    private class FakeAudio : AudioIo {
        var micOn = false
        var speaking = false
        var mic: ((ByteArray, Int) -> Unit)? = null
        override fun startMic(onChunk: (ByteArray, Int) -> Unit) { micOn = true; mic = onChunk }
        override fun stopMic() { micOn = false }
        override fun play(pcm: ByteArray) {}
        override fun clearPlayback() {}
        override fun isSpeaking() = speaking
        override fun release() {}
    }

    private class Rig(scope: TestScope) {
        val session = PhotoSession()
        val store = RelationshipStore(InMemoryKeyValueStore()).apply { set(RelationshipId.SON, Relationship("Bharani", "+919876543210")) }
        val contacts = ContactResolver(store, { false }, { "Demo" })
        val sharer = FakeSharer()
        val capturer = FakeCapturer()
        val conn = FakeConnection()
        val audio = FakeAudio()
        val users = mutableListOf<String>()
        var pending: CompletableDeferred<Boolean>? = null
        lateinit var live: LiveVoiceController

        val gate = ConfirmationGate { request ->
            val d = CompletableDeferred<Boolean>().also { pending = it }
            live.onConfirmationRequested(request)
            d.await().also { live.onConfirmationClosed(); pending = null }
        }

        val engine = KuralEngine(
            planner = { MockPlanner() },
            validator = ActionValidator({ contacts.configuredIds() }, { session.lastPhoto != null }),
            tools = listOf(CapturePhotoTool(capturer, session), SendPhotoTool(session, contacts, sharer)),
            gate = gate,
            trace = TraceLog(),
            say = {},
        )

        init {
            live = LiveVoiceController(
                scope = scope,
                host = object : LiveHost {
                    override suspend fun runPlan(plan: Plan) = engine.runPlan(plan, speakPlannerReply = false)
                    override fun userSaid(text: String) { users += text }
                    override fun kuralSaid(text: String) {}
                    override fun answerPendingConfirmation(text: String): Boolean = when (VoiceConfirmation.interpret(text)) {
                        VoiceConfirmation.Answer.YES -> { pending?.complete(true); true }
                        VoiceConfirmation.Answer.NO -> { pending?.complete(false); true }
                        else -> false
                    }
                    override fun stateChanged(state: LiveState, note: String?) {}
                },
                trace = TraceLog(),
                tokens = { LiveToken("tok", null) },
                defaultModel = { "gemini-3.8-live" },
                prompt = { "prompt" },
                connector = { _, _, _ -> conn },
                audioFactory = { audio },
            )
        }
    }

    private fun call(id: String, name: String, vararg args: Pair<String, String>) =
        LiveEvent.ToolCall(listOf(LiveFunctionCall(id, name, mapOf(*args), emptyList())), "{}")

    private fun lastResponse(conn: FakeConnection): JSONObject =
        JSONObject(conn.sent.last { it.contains("toolResponse") }).getJSONObject("toolResponse")
            .getJSONArray("functionResponses").getJSONObject(0)

    @Test fun voicePhotoToSonAsksPhoneThenShares() = runTest {
        val rig = Rig(this)
        rig.live.start()
        runCurrent()
        assertTrue(rig.conn.setup!!.contains("models/gemini-3.8-live"))
        rig.live.handle(LiveEvent.SetupComplete)
        assertTrue(rig.audio.micOn)

        rig.live.handle(LiveEvent.UserTranscript("photo eduthu en paiyanukku anuppu"))
        rig.live.handle(call("c1", "capture_photo"))
        val captured = lastResponse(rig.conn).getJSONObject("response")
        assertEquals("Photo எடுத்துட்டேன்.", captured.getString("result"))
        assertEquals("photo_taken_NOT_sent", captured.getString("status"))
        assertEquals(listOf("photo eduthu en paiyanukku anuppu"), rig.users)

        // Gemini now asks to send. The phone must ask the user; Gemini only gets "waiting".
        val sending = launch { rig.live.handle(call("c2", "send_photo", "recipient" to "son")) }
        runCurrent()
        val waiting = lastResponse(rig.conn)
        assertEquals("c2", waiting.getString("id"))
        assertEquals("waiting_for_user_confirmation", waiting.getJSONObject("response").getString("status"))
        assertTrue(rig.sharer.photos.isEmpty())

        // The user's own words decide.
        rig.live.handle(LiveEvent.UserTranscript("anuppu"))
        sending.join()
        assertEquals("Bharani", rig.sharer.photos.single().second.name)
        assertTrue(rig.conn.sent.last().contains("Kural tablet update") && rig.conn.sent.last().contains("share திரை"))
        rig.live.stop("test")
    }

    @Test fun geminiSayingYesCannotConfirm() = runTest {
        val rig = Rig(this)
        rig.live.start(); runCurrent()
        rig.live.handle(LiveEvent.SetupComplete)
        rig.live.handle(call("c1", "capture_photo"))
        val sending = launch { rig.live.handle(call("c2", "send_photo", "recipient" to "son")) }
        runCurrent()
        // Model output (its own speech transcript) is not the user.
        rig.live.handle(LiveEvent.ModelTranscript("anuppu, sending now"))
        // A second tool call while waiting is refused.
        rig.live.handle(call("c3", "send_photo", "recipient" to "son"))
        assertTrue(lastResponse(rig.conn).getJSONObject("response").getString("error").startsWith("busy"))
        assertTrue(rig.sharer.photos.isEmpty())
        rig.live.handle(LiveEvent.UserTranscript("vendam"))
        sending.join()
        assertTrue(rig.sharer.photos.isEmpty())
        assertTrue(rig.conn.sent.last().contains("the user said no"))
        rig.live.stop("test")
    }

    @Test fun unknownRecipientIsRejectedWithoutCamera() = runTest {
        val rig = Rig(this)
        rig.live.start(); runCurrent()
        rig.live.handle(LiveEvent.SetupComplete)
        rig.live.handle(LiveEvent.ToolCall(listOf(
            LiveFunctionCall("c1", "capture_photo", emptyMap(), emptyList()),
            LiveFunctionCall("c2", "send_photo", mapOf("recipient" to "nephew"), emptyList()),
        ), "{}"))
        assertEquals(0, rig.capturer.calls)
        val responses = JSONObject(rig.conn.sent.last()).getJSONObject("toolResponse").getJSONArray("functionResponses")
        assertEquals(2, responses.length())
        assertTrue(responses.getJSONObject(1).getJSONObject("response").getString("error").startsWith("rejected"))
        rig.live.stop("test")
    }

    /** 100 ms of loud 16 kHz PCM16: well above the barge-in threshold. */
    private fun loudChunk() = ByteArray(3200).also { b ->
        for (i in 0 until 1600) { val v = if (i % 2 == 0) 8000 else -8000; b[2 * i] = (v and 0xFF).toByte(); b[2 * i + 1] = (v shr 8).toByte() }
    }

    private fun audioSent(conn: FakeConnection) = conn.sent.count { it.contains("realtimeInput") && it.contains("audio") }

    @Test fun unclearAnswerToAConfirmationIsAskedAgain() = runTest {
        val rig = Rig(this)
        rig.live.start(); runCurrent(); rig.live.handle(LiveEvent.SetupComplete)
        rig.live.handle(call("c1", "capture_photo"))
        val sending = launch { rig.live.handle(call("c2", "send_photo", "recipient" to "son")) }
        runCurrent()

        rig.live.handle(LiveEvent.UserTranscript("hmm, which photo?"))
        rig.live.handle(LiveEvent.TurnComplete)
        assertTrue(rig.conn.sent.last().contains("not a clear yes"))
        assertTrue(rig.sharer.photos.isEmpty())

        rig.live.handle(LiveEvent.UserTranscript("சரிங்க"))
        sending.join()
        assertEquals(1, rig.sharer.photos.size)
        rig.live.stop("test done")
    }

    @Test fun micIsClosedWhileKuralAsksSoItCannotConfirmItself() = runTest {
        val rig = Rig(this)
        rig.live.start(); runCurrent(); rig.live.handle(LiveEvent.SetupComplete)
        rig.live.handle(call("c1", "capture_photo"))
        val sending = launch { rig.live.handle(call("c2", "send_photo", "recipient" to "son")) }
        runCurrent()

        val before = audioSent(rig.conn)
        rig.audio.speaking = true                       // Kural is asking "…அனுப்பட்டுமா?"
        repeat(5) { rig.audio.mic!!(loudChunk(), 3200) } // even loud sound (its own echo) is not sent
        assertEquals(before, audioSent(rig.conn))
        rig.audio.speaking = false                      // question finished: the user's answer goes through
        rig.audio.mic!!(loudChunk(), 3200)
        assertEquals(before + 1, audioSent(rig.conn))

        rig.live.handle(LiveEvent.UserTranscript("வேண்டாம்"))
        sending.join()
        assertTrue(rig.sharer.photos.isEmpty())
        rig.live.stop("test done")
    }

    @Test fun confirmationWithNoVoiceSessionOpensOneAndAsksAloud() = runTest {
        val rig = Rig(this)
        assertEquals(LiveState.OFF, rig.live.state)
        rig.live.askConfirmationByVoice(com.kural.app.tools.ConfirmationRequest("send_photo", "உங்க மகனுக்கு அனுப்பட்டுமா?"))
        runCurrent()
        rig.live.handle(LiveEvent.SetupComplete)
        assertTrue(rig.audio.micOn)
        assertTrue(rig.conn.sent.any { it.contains("waiting for the user's yes or no") && it.contains("அனுப்பட்டுமா") })
        rig.live.stop("test done")
    }

    @Test fun wakeModeStaysSilentUnlessCalledByName() = runTest {
        val rig = Rig(this)
        var handedOver = false
        rig.live.start(wakeAudio = { handedOver = true; listOf(loudChunk()) })
        runCurrent()
        rig.live.handle(LiveEvent.SetupComplete)
        assertTrue(handedOver)                                   // the speech heard before connecting is sent first
        assertTrue(audioSent(rig.conn) >= 1)
        assertTrue(rig.live.awaitingWakeWord)

        rig.live.handle(LiveEvent.UserTranscript("TV-ல news பாருங்க"))
        rig.live.handle(call("c1", "capture_photo"))             // Gemini tried to act: refused, nothing runs
        assertEquals(0, rig.capturer.calls)
        rig.live.handle(LiveEvent.TurnComplete)
        assertEquals(LiveState.OFF, rig.live.state)              // closed quietly, nothing added to the conversation
        assertTrue(rig.users.isEmpty())
    }

    @Test fun wakeWordOpensTheConversation() = runTest {
        val rig = Rig(this)
        rig.live.start(wakeAudio = { emptyList() })
        runCurrent()
        rig.live.handle(LiveEvent.SetupComplete)
        rig.live.handle(LiveEvent.UserTranscript("குரல், photo eduthu en paiyanukku anuppu"))
        assertTrue(!rig.live.awaitingWakeWord)
        rig.live.handle(call("c1", "capture_photo"))
        assertEquals(1, rig.capturer.calls)
        rig.live.stop("test")
    }

    @Test fun greetingIsSentWhenConnected() = runTest {
        val rig = Rig(this)
        rig.live.start(greeting = "Say you are awake and ready.")
        runCurrent()
        rig.live.handle(LiveEvent.SetupComplete)
        assertTrue(rig.conn.sent.any { it.contains("Say you are awake and ready.") })
        assertTrue(!rig.live.awaitingWakeWord)
        rig.live.stop("test")
    }
}
