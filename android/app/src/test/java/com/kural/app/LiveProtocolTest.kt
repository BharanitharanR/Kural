package com.kural.app

import com.kural.app.live.LiveEvent
import com.kural.app.live.LiveProtocol
import com.kural.app.planner.ActionValidator
import com.kural.app.planner.Plan
import com.kural.app.planner.ValidationResult
import org.json.JSONObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

class LiveProtocolTest {

    @Test fun setupDeclaresExactlyKuralToolsAsBlockingStrings() {
        val setup = JSONObject(LiveProtocol.setupMessage("gemini-3.8-live", "prompt")).getJSONObject("setup")
        assertEquals("models/gemini-3.8-live", setup.getString("model"))
        val decls = setup.getJSONArray("tools").getJSONObject(0).getJSONArray("functionDeclarations")
        val names = (0 until decls.length()).map { decls.getJSONObject(it).getString("name") }.toSet()
        assertEquals(setOf("capture_photo", "send_photo", "create_reminder", "open_app", "navigate", "share_text",
            "save_contact", "remove_contact", "list_contacts", "set_setting",
            "set_home_address", "request_help", "call_contact", "choose_provider", "set_wake_word"), names)
        val save = (0 until decls.length()).map { decls.getJSONObject(it) }.first { it.getString("name") == "save_contact" }
        assertTrue(save.getJSONObject("parameters").getJSONObject("properties").has("phone"))
        assertEquals(listOf("name", "relationship"),
            (0 until save.getJSONObject("parameters").getJSONArray("required").length()).map { save.getJSONObject("parameters").getJSONArray("required").getString(it) })
        for (i in 0 until decls.length()) assertEquals("BLOCKING", decls.getJSONObject(i).getString("behavior"))
        val send = (0 until decls.length()).map { decls.getJSONObject(it) }.first { it.getString("name") == "send_photo" }
        assertEquals("STRING", send.getJSONObject("parameters").getJSONObject("properties").getJSONObject("recipient").getString("type"))
        assertTrue(setup.has("inputAudioTranscription"))
    }

    @Test fun audioIsBase64Pcm16k() {
        val msg = JSONObject(LiveProtocol.audioMessage(byteArrayOf(1, 2, 3, 4), 2)).getJSONObject("realtimeInput").getJSONObject("audio")
        assertEquals("audio/pcm;rate=16000", msg.getString("mimeType"))
        assertEquals("AQI=", msg.getString("data"))
    }

    @Test fun parsesToolCallTranscriptsAndAudio() {
        val events = LiveProtocol.parse("""{"toolCall":{"functionCalls":[{"id":"c1","name":"send_photo","args":{"recipient":"son"}}]}}""")
        val call = (events.single() as LiveEvent.ToolCall).calls.single()
        assertEquals("c1", call.id)
        assertEquals(mapOf("recipient" to "son"), call.args)

        val content = LiveProtocol.parse("""{"serverContent":{"modelTurn":{"parts":[{"inlineData":{"mimeType":"audio/pcm;rate=24000","data":"AQI="}}]},
            "inputTranscription":{"text":"photo eduthu"},"outputTranscription":{"text":"சரி"},"turnComplete":true}}""")
        assertTrue(content.any { it is LiveEvent.Audio && it.pcm24k.contentEquals(byteArrayOf(1, 2)) })
        assertTrue(content.contains(LiveEvent.UserTranscript("photo eduthu")))
        assertTrue(content.contains(LiveEvent.ModelTranscript("சரி")))
        assertTrue(content.contains(LiveEvent.TurnComplete))
        assertEquals(listOf(LiveEvent.SetupComplete), LiveProtocol.parse("""{"setupComplete":{}}"""))
    }

    @Test fun nonStringArgsAreRejectedByThePhone() {
        val call = (LiveProtocol.parse("""{"toolCall":{"functionCalls":[{"id":"c1","name":"open_app","args":{"app":42}}]}}""").single() as LiveEvent.ToolCall).calls.single()
        val result = ActionValidator({ emptySet() }).validate(Plan(listOf(LiveProtocol.toPlannedAction(call)), ""))
        assertTrue(result is ValidationResult.Invalid)
    }

    @Test fun toolResponseShape() {
        val json = JSONObject(LiveProtocol.toolResponse(listOf(Triple("c1", "open_app", JSONObject().put("result", "ok")))))
        val r = json.getJSONObject("toolResponse").getJSONArray("functionResponses").getJSONObject(0)
        assertEquals("c1", r.getString("id"))
        assertEquals("ok", r.getJSONObject("response").getString("result"))
    }
}
