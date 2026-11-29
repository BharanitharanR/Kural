package com.kural.app.live

import com.kural.app.planner.PlannedAction
import com.kural.app.planner.ToolSpecs
import org.json.JSONArray
import org.json.JSONObject

/** One function call Gemini asked the phone to run. [args] are untrusted, like any planner output. */
data class LiveFunctionCall(val id: String, val name: String, val args: Map<String, String>, val badArgs: List<String>)

/** What a Live server message means to Kural. One WebSocket message can carry several. */
sealed class LiveEvent {
    data object SetupComplete : LiveEvent()
    data class Audio(val pcm24k: ByteArray) : LiveEvent()
    data class UserTranscript(val text: String) : LiveEvent()
    data class ModelTranscript(val text: String) : LiveEvent()
    data object Interrupted : LiveEvent()
    data object TurnComplete : LiveEvent()
    data class ToolCall(val calls: List<LiveFunctionCall>, val raw: String) : LiveEvent()
    data class ToolCallCancelled(val ids: List<String>) : LiveEvent()
    data object GoAway : LiveEvent()
}

/**
 * Gemini Live API wire format (raw WebSocket JSON). Pure functions so the protocol is unit-tested.
 * Reference: aistudio.google.com/api-reference/live
 */
object LiveProtocol {

    const val HOST = "wss://generativelanguage.googleapis.com"
    const val CONSTRAINED_PATH = "/ws/google.ai.generativelanguage.v1beta.GenerativeService.BidiGenerateContentConstrained"
    const val DEFAULT_MODEL = "gemini-3.8-live"
    const val INPUT_MIME = "audio/pcm;rate=16000"

    fun url(): String = HOST + CONSTRAINED_PATH

    /** Tool schema mirrors [ToolSpecs] exactly; every parameter is a required string. */
    private val TOOL_DOCS = mapOf(
        ToolSpecs.CAPTURE_PHOTO to "Open Kural's camera so the user can take a photo.",
        ToolSpecs.SEND_PHOTO to "Send the photo just taken to a family member. The phone asks the user to confirm.",
        ToolSpecs.CREATE_REMINDER to "Set a reminder notification on this tablet.",
        ToolSpecs.OPEN_APP to "Open an installed app by its plain name, e.g. YouTube.",
        ToolSpecs.NAVIGATE to "Show directions to a place.",
        ToolSpecs.SHARE_TEXT to "Send a short text message to a family member. The phone asks the user to confirm.",
        ToolSpecs.SAVE_CONTACT to "Add or update a person in the user's family list by voice. Read the name and number back first; the phone also asks the user to confirm.",
        ToolSpecs.REMOVE_CONTACT to "Remove a person from the user's family list. The phone asks the user to confirm.",
        ToolSpecs.LIST_CONTACTS to "Read back who is in the user's family list (numbers are masked).",
        ToolSpecs.SET_SETTING to "Turn a Kural setting on or off: demo_mode, or speak_replies (read answers aloud).",
    )
    private val PARAM_DOCS = mapOf(
        "recipient" to "Relationship id from the configured list, e.g. son. Never a name or phone number.",
        "time" to "Local time as 'YYYY-MM-DD HH:mm', or 'in N minutes'.",
        "text" to "The reminder or message text, in the user's own words.",
        "app" to "App name, e.g. YouTube.",
        "destination" to "Place name or address.",
        "relationship" to "One of: son, daughter, mother, father, wife, husband, brother, sister, friend, doctor, emergency_contact.",
        "name" to "The person's name as the user said it.",
        "phone" to "The phone number as digits only, e.g. 9876543210. Omit if the user did not say one.",
        "setting" to "demo_mode or speak_replies.",
        "value" to "on or off.",
    )

    fun functionDeclarations(): JSONArray = JSONArray().apply {
        ToolSpecs.arguments.forEach { (tool, params) ->
            val properties = JSONObject()
            ToolSpecs.allowedArguments(tool).sorted().forEach { p ->
                properties.put(p, JSONObject().put("type", "STRING").put("description", PARAM_DOCS[p]))
            }
            put(JSONObject().apply {
                put("name", tool)
                put("description", TOOL_DOCS[tool])
                // BLOCKING: Gemini waits for our result, so steps run in order and confirmation happens first.
                put("behavior", "BLOCKING")
                if (ToolSpecs.allowedArguments(tool).isNotEmpty()) {
                    put("parameters", JSONObject()
                        .put("type", "OBJECT")
                        .put("properties", properties)
                        .put("required", JSONArray(params.sorted())))
                }
            })
        }
    }

    fun setupMessage(model: String, systemPrompt: String): String = JSONObject().put("setup", JSONObject().apply {
        put("model", if (model.startsWith("models/")) model else "models/$model")
        put("generationConfig", JSONObject().put("responseModalities", JSONArray().put("AUDIO")))
        put("systemInstruction", JSONObject().put("parts", JSONArray().put(JSONObject().put("text", systemPrompt))))
        put("tools", JSONArray().put(JSONObject().put("functionDeclarations", functionDeclarations())))
        put("inputAudioTranscription", JSONObject())
        put("outputAudioTranscription", JSONObject())
        put("realtimeInputConfig", JSONObject().put("automaticActivityDetection",
            JSONObject().put("silenceDurationMs", 900)))
    }).toString()

    fun audioMessage(pcm16k: ByteArray, length: Int = pcm16k.size): String = JSONObject().put("realtimeInput",
        JSONObject().put("audio", JSONObject()
            .put("mimeType", INPUT_MIME)
            .put("data", java.util.Base64.getEncoder().encodeToString(pcm16k.copyOf(length))))).toString()

    fun textMessage(text: String): String =
        JSONObject().put("realtimeInput", JSONObject().put("text", text)).toString()

    fun audioStreamEnd(): String =
        JSONObject().put("realtimeInput", JSONObject().put("audioStreamEnd", true)).toString()

    /** [results] maps call id -> (name, response object). */
    fun toolResponse(results: List<Triple<String, String, JSONObject>>): String {
        val responses = JSONArray()
        results.forEach { (id, name, response) ->
            responses.put(JSONObject().put("id", id).put("name", name).put("response", response))
        }
        return JSONObject().put("toolResponse", JSONObject().put("functionResponses", responses)).toString()
    }

    fun parse(message: String): List<LiveEvent> {
        val root = JSONObject(message)
        val events = mutableListOf<LiveEvent>()
        if (root.has("setupComplete")) events += LiveEvent.SetupComplete
        root.optJSONObject("serverContent")?.let { content ->
            content.optJSONObject("modelTurn")?.optJSONArray("parts")?.let { parts ->
                for (i in 0 until parts.length()) {
                    val data = parts.getJSONObject(i).optJSONObject("inlineData")?.optString("data").orEmpty()
                    if (data.isNotEmpty()) events += LiveEvent.Audio(java.util.Base64.getDecoder().decode(data))
                }
            }
            content.optJSONObject("inputTranscription")?.optString("text")?.takeIf { it.isNotBlank() }
                ?.let { events += LiveEvent.UserTranscript(it) }
            content.optJSONObject("outputTranscription")?.optString("text")?.takeIf { it.isNotBlank() }
                ?.let { events += LiveEvent.ModelTranscript(it) }
            if (content.optBoolean("interrupted")) events += LiveEvent.Interrupted
            if (content.optBoolean("turnComplete")) events += LiveEvent.TurnComplete
        }
        root.optJSONObject("toolCall")?.optJSONArray("functionCalls")?.let { calls ->
            events += LiveEvent.ToolCall((0 until calls.length()).map { i -> parseCall(calls.getJSONObject(i)) }, message)
        }
        root.optJSONObject("toolCallCancellation")?.optJSONArray("ids")?.let { ids ->
            events += LiveEvent.ToolCallCancelled((0 until ids.length()).map { ids.getString(it) })
        }
        if (root.has("goAway")) events += LiveEvent.GoAway
        return events
    }

    private fun parseCall(call: JSONObject): LiveFunctionCall {
        val argsJson = call.optJSONObject("args") ?: JSONObject()
        val args = mutableMapOf<String, String>()
        val bad = mutableListOf<String>()
        argsJson.keys().forEach { key ->
            val value = argsJson.get(key)
            if (value is String) args[key] = value else bad += key
        }
        return LiveFunctionCall(call.optString("id"), call.optString("name"), args, bad)
    }

    /** A Live tool call becomes an ordinary untrusted planner step. Non-string args become an unknown key → rejected. */
    fun toPlannedAction(call: LiveFunctionCall): PlannedAction =
        PlannedAction(call.name, call.args + call.badArgs.associateWith { "<non-string>" }.mapKeys { "bad_${it.key}" })
}
