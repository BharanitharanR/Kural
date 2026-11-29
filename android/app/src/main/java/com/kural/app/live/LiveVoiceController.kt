package com.kural.app.live

import com.kural.app.EngineOutcome
import com.kural.app.debug.KuralLog
import com.kural.app.debug.TraceLog
import com.kural.app.debug.TraceStage
import com.kural.app.planner.Plan
import com.kural.app.tools.ConfirmationRequest
import com.kural.app.tools.RunOutcome
import com.kural.app.tools.ToolResult
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Job
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import org.json.JSONObject

enum class LiveState { OFF, CONNECTING, LISTENING }

/** What the controller needs from the app. Kept as a seam so the protocol logic is unit-testable. */
interface LiveHost {
    suspend fun runPlan(plan: Plan): EngineOutcome
    fun userSaid(text: String)
    fun kuralSaid(text: String)
    /** Returns true if [text] answered a pending confirmation (the phone decides, not Gemini). */
    fun answerPendingConfirmation(text: String): Boolean
    fun stateChanged(state: LiveState, note: String? = null)
}

/** Opens a Live socket. Split out so tests can fake the network. */
fun interface LiveConnector {
    fun open(token: String, onEvents: (List<LiveEvent>) -> Unit, onClosed: (String, Boolean) -> Unit): LiveConnection
}

interface LiveConnection {
    fun connect(setupJson: String)
    fun send(json: String): Boolean
    fun close()
}

interface AudioIo {
    fun startMic(onChunk: (ByteArray, Int) -> Unit)
    fun stopMic()
    fun play(pcm: ByteArray)
    fun clearPlayback()
    fun isSpeaking(): Boolean
    fun release()
}

/**
 * Talk → Gemini Live → tool calls → phone validator/confirmation/router → results back to Gemini.
 *
 * Confirmation is never delegated: when a sensitive tool needs a yes, the pending tool call is answered with
 * "waiting_for_user_confirmation" so Gemini can ask aloud, while the phone waits for the user's own button press or
 * transcribed "அனுப்பு" / "வேண்டாம்". The final outcome is then reported to Gemini as a tablet update.
 */
class LiveVoiceController(
    private val scope: CoroutineScope,
    private val host: LiveHost,
    private val trace: TraceLog,
    private val tokens: suspend () -> LiveToken,
    private val defaultModel: () -> String,
    private val prompt: () -> String,
    private val connector: LiveConnector,
    private val audioFactory: () -> AudioIo,
    private val idleTimeoutMs: Long = 90_000,
) {
    var state = LiveState.OFF
        private set

    private var connection: LiveConnection? = null
    private var audio: AudioIo? = null
    private val userText = StringBuilder()
    private val kuralText = StringBuilder()
    private var pendingCalls: List<LiveFunctionCall>? = null
    private var confirmationOpen = false
    private var lastActivity = 0L
    private var idleJob: Job? = null

    fun toggle() = if (state == LiveState.OFF) start() else stop("stopped by user")

    fun start() {
        if (state != LiveState.OFF) return
        setState(LiveState.CONNECTING)
        scope.launch {
            val token = try {
                tokens()
            } catch (e: Exception) {
                fail("token: ${e.message}")
                return@launch
            }
            val model = token.model ?: defaultModel()
            trace.add(TraceStage.PLANNER_REQUEST, "Gemini Live session → $model (ephemeral token)")
            KuralLog.event("live_connecting", "model" to model)
            val conn = connector.open(token.token, ::onEventsFromSocket) { reason, error ->
                scope.launch { if (state != LiveState.OFF) { if (error) fail(reason) else stop(reason) } }
            }
            connection = conn
            conn.connect(LiveProtocol.setupMessage(model, prompt()))
        }
    }

    fun stop(reason: String) {
        if (state == LiveState.OFF) return
        KuralLog.event("live_stopped")
        trace.add(TraceStage.TOOL_RESULT, "Live session ended: $reason")
        idleJob?.cancel()
        audio?.stopMic()
        audio?.release()
        audio = null
        connection?.close()
        connection = null
        flushTranscripts()
        pendingCalls = null
        confirmationOpen = false
        setState(LiveState.OFF)
    }

    /** Called by the app's confirmation gate when a Live-triggered sensitive tool needs a yes. */
    fun onConfirmationRequested(request: ConfirmationRequest) {
        confirmationOpen = true
        val calls = pendingCalls ?: return
        pendingCalls = null
        val response = JSONObject()
            .put("status", "waiting_for_user_confirmation")
            .put("say_to_user", request.message)
            .put("instruction", "Ask the user this question now. Do not call any tool. The tablet will report the result.")
        send(LiveProtocol.toolResponse(calls.map { Triple(it.id, it.name, response) }))
    }

    fun onConfirmationClosed() {
        confirmationOpen = false
    }

    private fun onEventsFromSocket(events: List<LiveEvent>) {
        scope.launch { events.forEach { handle(it) } }
    }

    internal suspend fun handle(event: LiveEvent) {
        when (event) {
            LiveEvent.SetupComplete -> {
                val io = audioFactory().also { audio = it }
                io.startMic { chunk, length ->
                    // Half-duplex: while Kural is talking the mic stays quiet, so it never hears itself.
                    if (!io.isSpeaking()) connection?.send(LiveProtocol.audioMessage(chunk, length))
                }
                touch()
                setState(LiveState.LISTENING)
                KuralLog.event("live_listening")
            }
            is LiveEvent.Audio -> audio?.play(event.pcm24k)
            is LiveEvent.UserTranscript -> {
                touch()
                userText.append(event.text)
                if (confirmationOpen && host.answerPendingConfirmation(userText.toString())) userText.clear()
            }
            is LiveEvent.ModelTranscript -> kuralText.append(event.text)
            LiveEvent.Interrupted -> audio?.clearPlayback()
            LiveEvent.TurnComplete -> flushTranscripts()
            is LiveEvent.ToolCall -> onToolCall(event)
            is LiveEvent.ToolCallCancelled -> trace.add(TraceStage.TOOL_RESULT, "Gemini cancelled ${event.ids}; the phone ignores cancellations of steps already confirmed")
            LiveEvent.GoAway -> stop("server going away")
        }
    }

    private suspend fun onToolCall(event: LiveEvent.ToolCall) {
        touch()
        flushUser()
        trace.add(TraceStage.LLM_RESPONSE, event.raw.take(2000))
        if (confirmationOpen || pendingCalls != null) {
            send(LiveProtocol.toolResponse(event.calls.map {
                Triple(it.id, it.name, JSONObject().put("error", "busy: waiting for the user's confirmation"))
            }))
            return
        }
        pendingCalls = event.calls
        val plan = Plan(event.calls.map(LiveProtocol::toPlannedAction), spokenResponse = "")
        val outcome = host.runPlan(plan)
        val results = responsesFor(event.calls, outcome)
        val stillPending = pendingCalls
        pendingCalls = null
        if (stillPending != null) {
            send(LiveProtocol.toolResponse(results))
        } else {
            // The calls were already answered with "waiting_for_user_confirmation"; tell Gemini what happened.
            val summary = results.joinToString("; ") { (_, name, r) -> "$name: ${r.optString("result", r.optString("error"))}" }
            send(LiveProtocol.textMessage("[Kural tablet update, not the user] $summary. Tell the user this in one short sentence."))
        }
        trace.add(TraceStage.TOOL_RESULT, "→ Gemini: " + results.joinToString { (_, n, r) -> "$n=$r" })
    }

    internal fun responsesFor(calls: List<LiveFunctionCall>, outcome: EngineOutcome): List<Triple<String, String, JSONObject>> {
        fun err(msg: String) = JSONObject().put("error", msg)
        val perCall: List<JSONObject> = when (outcome) {
            is EngineOutcome.Rejected -> calls.map { err("rejected by the tablet: ${outcome.userMessage.ifBlank { outcome.reason }}") }
            is EngineOutcome.Ran -> {
                val (done, stopTool, stopMsg) = when (val run = outcome.outcome) {
                    is RunOutcome.Completed -> Triple(run.results, null, null)
                    is RunOutcome.Cancelled -> Triple(run.results, run.atTool, "the user said no; nothing was sent")
                    is RunOutcome.Failed -> Triple(run.results.filter { it.second !is ToolResult.Error }, run.atTool, run.message)
                }
                calls.mapIndexed { i, _ ->
                    when {
                        i < done.size -> when (val r = done[i].second) {
                            is ToolResult.Success -> JSONObject().put("result", r.message).also { json ->
                                // Gemini once said "photo sent" after only taking it. Spell out the state.
                                if (calls[i].name == com.kural.app.planner.ToolSpecs.CAPTURE_PHOTO) {
                                    json.put("status", "photo_taken_NOT_sent")
                                    json.put("next", "If the user asked to send it, call send_photo now with the recipient. " +
                                        "Do not say it was sent until send_photo returns a result saying so.")
                                }
                            }
                            is ToolResult.Error -> err(r.message)
                            is ToolResult.RequiresConfirmation -> err("not confirmed")
                        }
                        i == done.size && stopTool != null -> err(stopMsg ?: "stopped")
                        else -> err("not run because an earlier step stopped")
                    }
                }
            }
            is EngineOutcome.Clarification -> calls.map { err(outcome.question) }
            is EngineOutcome.PlannerFailed -> calls.map { err(outcome.message) }
        }
        return calls.zip(perCall) { c, r -> Triple(c.id, c.name, r) }
    }

    private fun flushUser() {
        if (userText.isNotBlank()) {
            val text = userText.toString().trim()
            trace.add(TraceStage.USER_INPUT, "🎤 $text")
            host.userSaid(text)
        }
        userText.clear()
    }

    private fun flushTranscripts() {
        flushUser()
        if (kuralText.isNotBlank()) host.kuralSaid(kuralText.toString().trim())
        kuralText.clear()
    }

    private fun touch() {
        lastActivity = System.currentTimeMillis()
        if (idleJob?.isActive == true) return
        idleJob = scope.launch {
            while (state != LiveState.OFF) {
                delay(5_000)
                val busy = confirmationOpen || pendingCalls != null || audio?.isSpeaking() == true
                if (!busy && System.currentTimeMillis() - lastActivity > idleTimeoutMs) {
                    stop("idle")
                    return@launch
                }
            }
        }
    }

    private fun send(json: String) {
        connection?.send(json)
    }

    private fun fail(reason: String) {
        KuralLog.event("live_failed")
        trace.add(TraceStage.ERROR, "Gemini Live: $reason")
        val wasActive = state != LiveState.OFF
        stop(reason)
        if (wasActive) host.stateChanged(LiveState.OFF, "Voice இணைப்பு கிடைக்கல. Type பண்ணுங்க, அல்லது மறுபடி mic-ஐ அழுத்துங்க.")
    }

    private fun setState(s: LiveState) {
        state = s
        host.stateChanged(s)
    }
}

/** Real Android wiring for [LiveConnector] and [AudioIo]. */
object AndroidLive {
    val connector = LiveConnector { token, onEvents, onClosed ->
        val session = GeminiLiveSession(token, onEvents, onClosed)
        object : LiveConnection {
            override fun connect(setupJson: String) = session.connect(setupJson)
            override fun send(json: String) = session.send(json)
            override fun close() = session.close()
        }
    }

    fun audio(): AudioIo = object : AudioIo {
        private val player = LivePlayer()
        private var mic: MicStreamer? = null
        override fun startMic(onChunk: (ByteArray, Int) -> Unit) { mic = MicStreamer(onChunk).also { it.start() } }
        override fun stopMic() { mic?.stop(); mic = null }
        override fun play(pcm: ByteArray) { player.play(pcm) }
        override fun clearPlayback() = player.clear()
        override fun isSpeaking() = player.isSpeaking()
        override fun release() = player.release()
    }
}

