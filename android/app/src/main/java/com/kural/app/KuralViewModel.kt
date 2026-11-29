package com.kural.app

import android.app.Application
import androidx.lifecycle.AndroidViewModel
import androidx.lifecycle.viewModelScope
import com.kural.app.camera.KuralCameraController
import com.kural.app.contacts.ContactResolver
import com.kural.app.contacts.Relationship
import com.kural.app.contacts.RelationshipId
import com.kural.app.contacts.RelationshipStore
import com.kural.app.debug.TraceLog
import com.kural.app.debug.TraceStage
import com.kural.app.network.KuralApi
import com.kural.app.planner.ActionValidator
import com.kural.app.planner.MockPlanner
import com.kural.app.planner.Planner
import com.kural.app.planner.RemotePlanner
import com.kural.app.live.AndroidLive
import com.kural.app.live.LiveHost
import com.kural.app.live.LiveState
import com.kural.app.live.LivePrompt
import com.kural.app.live.LiveTokenSource
import com.kural.app.live.LiveVoiceController
import com.kural.app.planner.Plan
import com.kural.app.storage.PlannerMode
import com.kural.app.storage.VoiceEngine
import com.kural.app.storage.PreferencesStore
import com.kural.app.storage.SharedPreferencesStore
import com.kural.app.tools.AndroidAppLauncher
import com.kural.app.tools.AndroidNavigator
import com.kural.app.tools.AndroidReminderScheduler
import com.kural.app.tools.AndroidSharer
import com.kural.app.tools.CapturePhotoTool
import com.kural.app.tools.CapturedPhoto
import com.kural.app.tools.ConfirmationGate
import com.kural.app.tools.ConfirmationRequest
import com.kural.app.tools.CreateReminderTool
import com.kural.app.tools.NavigateTool
import com.kural.app.tools.OpenAppTool
import com.kural.app.tools.PhotoCapturer
import com.kural.app.tools.PhotoSession
import com.kural.app.tools.SendPhotoTool
import com.kural.app.tools.ShareTextTool
import com.kural.app.voice.AndroidSpeechInput
import com.kural.app.voice.Speaker
import com.kural.app.voice.SpeechUnavailableException
import com.kural.app.voice.VoiceConfirmation
import kotlinx.coroutines.CompletableDeferred
import kotlinx.coroutines.Job
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.launch

enum class Screen { HOME, SETUP, SETTINGS, DEBUG }

data class ChatMessage(val id: Long, val fromUser: Boolean, val text: String)

data class UiState(
    val screen: Screen = Screen.HOME,
    val messages: List<ChatMessage> = emptyList(),
    val busy: Boolean = false,
    val listening: Boolean = false,
    val partialSpeech: String? = null,
    val pendingConfirmation: ConfirmationRequest? = null,
    val cameraOpen: Boolean = false,
    val demoMode: Boolean = false,
    val voiceAvailable: Boolean = true,
    val showDebug: Boolean = true,
    /** Gemini Live voice session state (the mic button reflects it). */
    val live: LiveState = LiveState.OFF,
    /** False until at least one person is set up; the home screen then hints how to add one by voice. */
    val hasPeople: Boolean = false,
)

class KuralViewModel(app: Application) : AndroidViewModel(app) {

    val prefs = PreferencesStore(SharedPreferencesStore(app))
    val relationships = RelationshipStore(SharedPreferencesStore(app))
    val trace = TraceLog()

    private val contacts = ContactResolver(relationships, { prefs.demoMode }, { prefs.demoRecipientName })
    private val api = KuralApi({ prefs.backendUrl })
    private val speech: AndroidSpeechInput = AndroidSpeechInput(app, { prefs.voiceLanguage }) { partial ->
        _state.update { it.copy(partialSpeech = partial) }
    }
    private val speaker = Speaker(app)

    private val _state = MutableStateFlow(
        UiState(
            demoMode = prefs.demoMode, voiceAvailable = voiceAvailable(), showDebug = prefs.showDebugPanel,
            hasPeople = relationships.all().isNotEmpty(),
        ),
    )
    val state: StateFlow<UiState> = _state.asStateFlow()

    private var confirmation: CompletableDeferred<Boolean>? = null
    private var photo: CompletableDeferred<CapturedPhoto?>? = null
    private var nextId = 0L
    private var work: Job? = null

    private val gate = ConfirmationGate { request ->
        val answer = CompletableDeferred<Boolean>().also { confirmation = it }
        _state.update { it.copy(pendingConfirmation = request) }
        if (live.state != LiveState.OFF) live.onConfirmationRequested(request)
        try {
            answer.await()
        } finally {
            confirmation = null
            live.onConfirmationClosed()
            _state.update { it.copy(pendingConfirmation = null) }
        }
    }

    private val capturer = PhotoCapturer {
        val result = CompletableDeferred<CapturedPhoto?>().also { photo = it }
        _state.update { it.copy(cameraOpen = true) }
        try {
            result.await()
        } finally {
            photo = null
            _state.update { it.copy(cameraOpen = false) }
        }
    }

    private val session = PhotoSession()
    private val mockPlanner = MockPlanner()
    private val remotePlanner = RemotePlanner(
        api = api,
        relationshipNames = { contacts.namesForPlanner() },
        useServerMock = { prefs.plannerMode == PlannerMode.SERVER_MOCK },
        locale = { prefs.voiceLanguage },
    )

    private val engine = KuralEngine(
        planner = ::activePlanner,
        validator = ActionValidator(
            configuredRelationships = { contacts.configuredIds() },
            photoAlreadyCaptured = { live.state != LiveState.OFF && session.lastPhoto != null },
        ),
        tools = listOf(
            CapturePhotoTool(capturer, session),
            SendPhotoTool(session, contacts, AndroidSharer(app)),
            CreateReminderTool(AndroidReminderScheduler(app)),
            OpenAppTool(AndroidAppLauncher(app)),
            NavigateTool(AndroidNavigator(app)),
            ShareTextTool(contacts, AndroidSharer(app)),
            com.kural.app.tools.SaveContactTool(relationships),
            com.kural.app.tools.RemoveContactTool(relationships),
            com.kural.app.tools.ListContactsTool(relationships),
            com.kural.app.tools.SetSettingTool(prefs) { refreshSettings() },
        ),
        gate = gate,
        trace = trace,
        say = ::kuralSays,
    )

    private val liveTokens = LiveTokenSource(prefs, api) {
        com.kural.app.network.PlanRequest(
            text = "(live voice session)",
            relationshipNames = contacts.namesForPlanner(),
            now = java.time.OffsetDateTime.now().withNano(0).toString(),
            locale = prefs.voiceLanguage,
        )
    }

    private val live: LiveVoiceController = LiveVoiceController(
        scope = viewModelScope,
        host = object : LiveHost {
            override suspend fun runPlan(plan: Plan): EngineOutcome {
                _state.update { it.copy(busy = true) }
                try {
                    return engine.runPlan(plan, speakPlannerReply = false)
                } finally {
                    _state.update { it.copy(busy = false) }
                    refreshSettings() // a voice set-up tool may have changed people or settings
                }
            }
            override fun userSaid(text: String) = addMessage(fromUser = true, text = text)
            override fun kuralSaid(text: String) = addMessage(fromUser = false, text = text)
            override fun answerPendingConfirmation(text: String): Boolean = when (VoiceConfirmation.interpret(text)) {
                VoiceConfirmation.Answer.YES -> { addMessage(true, text); answerConfirmation(true); true }
                VoiceConfirmation.Answer.NO -> { addMessage(true, text); answerConfirmation(false); true }
                VoiceConfirmation.Answer.UNCLEAR -> false
            }
            override fun stateChanged(state: LiveState, note: String?) {
                if (state == LiveState.OFF) session.lastPhoto = null
                _state.update { it.copy(live = state, listening = state == LiveState.LISTENING) }
                note?.let(::kuralSays)
            }
        },
        trace = trace,
        tokens = { liveTokens.token() },
        defaultModel = { prefs.liveModel },
        prompt = {
            LivePrompt.build(
                contacts.namesForPlanner(),
                java.time.OffsetDateTime.now().withNano(0).toString(),
            )
        },
        connector = AndroidLive.connector,
        audioFactory = AndroidLive::audio,
    )

    init {
        KuralCameraController.deleteOldPhotos(app, keepNewest = 1)
        viewModelScope.launch {
            com.kural.app.tools.ShareEvents.picked.collect { appName ->
                trace.add(TraceStage.TOOL_RESULT, "share sheet: user picked $appName")
                kuralSays("$appName திறந்திருக்கேன். அங்க Send அழுத்துங்க.")
            }
        }
    }

    private fun voiceAvailable(): Boolean = when (prefs.voiceEngine) {
        VoiceEngine.GEMINI_LIVE -> true
        VoiceEngine.ANDROID -> speech.isAvailable()
    }

    /** Debug builds only: a short-lived Live token pushed by docs/mint_live_token.sh. */
    fun acceptDevLiveToken(token: String?) {
        if (!BuildConfig.DEBUG || token.isNullOrBlank()) return
        prefs.liveDevToken = token
        trace.add(TraceStage.TOOL_RESULT, "Developer Live token received (${token.length} chars)")
    }

    private fun activePlanner(): Planner = when {
        prefs.demoMode -> mockPlanner
        prefs.plannerMode == PlannerMode.DEVICE_MOCK -> mockPlanner
        else -> remotePlanner
    }

    /** Typed text and recognised speech both come in here. */
    fun submit(raw: String) {
        val text = raw.trim()
        if (text.isEmpty()) return
        addMessage(fromUser = true, text = text)

        if (confirmation != null) {
            when (VoiceConfirmation.interpret(text)) {
                VoiceConfirmation.Answer.YES -> answerConfirmation(true)
                VoiceConfirmation.Answer.NO -> answerConfirmation(false)
                VoiceConfirmation.Answer.UNCLEAR -> kuralSays("“அனுப்பு” அல்லது “வேண்டாம்” சொல்லுங்க.")
            }
            return
        }
        if (work?.isActive == true) {
            kuralSays("ஒரு நிமிஷம், முந்தைய வேலை முடியட்டும்.")
            return
        }
        session.lastPhoto = null
        work = viewModelScope.launch {
            _state.update { it.copy(busy = true) }
            try {
                engine.handle(text)
            } finally {
                _state.update { it.copy(busy = false) }
                refreshSettings()
            }
        }
    }

    fun answerConfirmation(yes: Boolean) {
        confirmation?.complete(yes)
    }

    fun onPhotoCaptured(uri: String) {
        photo?.complete(CapturedPhoto(uri))
    }

    fun onCameraCancelled() {
        photo?.complete(null)
    }

    fun runDemo() = submit(DEMO_PHRASE)

    fun startListening() {
        if (prefs.voiceEngine == VoiceEngine.GEMINI_LIVE) {
            live.toggle()
            return
        }
        if (_state.value.listening) return
        viewModelScope.launch {
            _state.update { it.copy(listening = true, partialSpeech = null) }
            val heard = try {
                speech.listen()
            } catch (e: SpeechUnavailableException) {
                trace.add(TraceStage.ERROR, "voice: ${e.message}")
                kuralSays(e.message ?: "Voice வேலை செய்யல. Type பண்ணுங்க.")
                null
            } finally {
                _state.update { it.copy(listening = false, partialSpeech = null) }
            }
            heard?.let(::submit)
        }
    }

    fun open(screen: Screen) = _state.update { it.copy(screen = screen) }

    fun saveRelationships(entries: Map<RelationshipId, Relationship?>) {
        entries.forEach { (id, rel) -> relationships.set(id, rel) }
        refreshSettings()
        open(Screen.HOME)
    }

    fun refreshSettings() = _state.update {
        it.copy(
            demoMode = prefs.demoMode, showDebug = prefs.showDebugPanel, voiceAvailable = voiceAvailable(),
            hasPeople = relationships.all().isNotEmpty(),
        )
    }

    suspend fun testBackend(): Boolean = api.health()

    private fun kuralSays(text: String) {
        addMessage(fromUser = false, text = text)
        // In a Live session Gemini speaks for Kural; the tablet's own TTS would talk over it.
        if (prefs.speakReplies && live.state == LiveState.OFF) speaker.speak(text)
    }

    private fun addMessage(fromUser: Boolean, text: String) {
        _state.update { it.copy(messages = (it.messages + ChatMessage(nextId++, fromUser, text)).takeLast(60)) }
    }

    override fun onCleared() {
        live.stop("app closed")
        speaker.shutdown()
        super.onCleared()
    }

    companion object {
        const val DEMO_PHRASE = "Kural, photo eduthu en paiyanukku anuppu."
    }
}
