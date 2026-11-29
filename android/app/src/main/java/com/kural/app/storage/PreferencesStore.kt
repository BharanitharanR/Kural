package com.kural.app.storage

import android.content.Context
import com.kural.app.BuildConfig

/** Minimal key-value seam so stores can be unit-tested without Android. */
interface KeyValueStore {
    fun getString(key: String): String?
    fun putString(key: String, value: String?)
}

class InMemoryKeyValueStore : KeyValueStore {
    private val map = mutableMapOf<String, String>()
    override fun getString(key: String) = map[key]
    override fun putString(key: String, value: String?) {
        if (value == null) map.remove(key) else map[key] = value
    }
}

class SharedPreferencesStore(context: Context) : KeyValueStore {
    private val prefs = context.getSharedPreferences("kural", Context.MODE_PRIVATE)
    override fun getString(key: String): String? = prefs.getString(key, null)
    override fun putString(key: String, value: String?) {
        prefs.edit().apply { if (value == null) remove(key) else putString(key, value) }.apply()
    }
}

enum class VoiceEngine(val label: String) {
    GEMINI_LIVE("Gemini Live (talks back)"),
    ANDROID("Android speech recogniser"),
}

enum class PlannerMode(val label: String) {
    SERVER("Server (Gemini)"),
    SERVER_MOCK("Server mock"),
    DEVICE_MOCK("On-device mock (no server)"),
}

/** App settings. Everything lives on the device; nothing here is secret. */
class PreferencesStore(private val kv: KeyValueStore) {

    var backendUrl: String
        get() = kv.getString(KEY_BACKEND_URL) ?: BuildConfig.DEFAULT_BACKEND_URL
        set(value) = kv.putString(KEY_BACKEND_URL, value.trim().trimEnd('/'))

    var plannerMode: PlannerMode
        get() = kv.getString(KEY_PLANNER_MODE)
            ?.let { runCatching { PlannerMode.valueOf(it) }.getOrNull() }
            ?: PlannerMode.SERVER
        set(value) = kv.putString(KEY_PLANNER_MODE, value.name)

    /** Demo mode: deterministic on-device planner and a single clearly-named demo recipient. */
    var demoMode: Boolean
        get() = kv.getString(KEY_DEMO_MODE) == "true"
        set(value) = kv.putString(KEY_DEMO_MODE, value.toString())

    var demoRecipientName: String
        get() = kv.getString(KEY_DEMO_NAME) ?: "Demo contact"
        set(value) = kv.putString(KEY_DEMO_NAME, value.trim())

    var showDebugPanel: Boolean
        get() = kv.getString(KEY_DEBUG) != "false"
        set(value) = kv.putString(KEY_DEBUG, value.toString())

    /** Locale handed to the speech recogniser, e.g. ta-IN, en-IN, hi-IN. The planner needs none. */
    var voiceLanguage: String
        get() = kv.getString(KEY_VOICE_LANG) ?: "ta-IN"
        set(value) = kv.putString(KEY_VOICE_LANG, value)

    var speakReplies: Boolean
        get() = kv.getString(KEY_SPEAK) != "false"
        set(value) = kv.putString(KEY_SPEAK, value.toString())

    var voiceEngine: VoiceEngine
        get() = kv.getString(KEY_VOICE_ENGINE)?.let { runCatching { VoiceEngine.valueOf(it) }.getOrNull() }
            ?: VoiceEngine.GEMINI_LIVE
        set(value) = kv.putString(KEY_VOICE_ENGINE, value.name)

    var liveModel: String
        get() = kv.getString(KEY_LIVE_MODEL)?.takeIf { it.isNotBlank() } ?: "gemini-3.8-live"
        set(value) = kv.putString(KEY_LIVE_MODEL, value.trim())

    /** Short-lived Live token pushed by docs/mint_live_token.sh in debug builds. Never an API key. */
    var liveDevToken: String?
        get() = kv.getString(KEY_LIVE_TOKEN)
        set(value) = kv.putString(KEY_LIVE_TOKEN, value?.trim()?.takeIf { it.isNotEmpty() })

    /** Where help should come to. Stays on the tablet; sent to the backend only with a confirmed request_help. */
    var homeAddress: String?
        get() = kv.getString(KEY_HOME_ADDRESS)?.takeIf { it.isNotBlank() }
        set(value) = kv.putString(KEY_HOME_ADDRESS, value?.trim()?.takeIf { it.isNotEmpty() })

    /** Random id made on first use; identifies this tablet's conversation to the backend. Not personal data. */
    val sessionId: String
        get() = kv.getString(KEY_SESSION_ID) ?: java.util.UUID.randomUUID().toString().also { kv.putString(KEY_SESSION_ID, it) }

    /** What the user calls Kural by. Changed by voice ("இனிமே ‘அம்மா’ன்னு கூப்பிட்டா கேளு"). */
    var wakeWord: String
        get() = kv.getString(KEY_WAKE_WORD)?.takeIf { it.isNotBlank() } ?: com.kural.app.live.WakeWord.DEFAULT
        set(value) = kv.putString(KEY_WAKE_WORD, value.trim().takeIf { it.isNotEmpty() })

    /** Listen for the wake word between conversations (on by default). Off: tap the wave to talk. */
    var wakeWordEnabled: Boolean
        get() = kv.getString(KEY_WAKE_ON) != "false"
        set(value) = kv.putString(KEY_WAKE_ON, value.toString())

    /** Mic fully off (no conversation, no listening for the name) until the user unmutes with a tap. */
    var muted: Boolean
        get() = kv.getString(KEY_MUTED) == "true"
        set(value) = kv.putString(KEY_MUTED, value.toString())

    private companion object {
        const val KEY_MUTED = "muted"
        const val KEY_WAKE_WORD = "wake_word"
        const val KEY_WAKE_ON = "wake_word_enabled"
        const val KEY_SESSION_ID = "session_id"
        const val KEY_HOME_ADDRESS = "home_address"
        const val KEY_VOICE_ENGINE = "voice_engine"
        const val KEY_LIVE_MODEL = "live_model"
        const val KEY_LIVE_TOKEN = "live_dev_token"
        const val KEY_BACKEND_URL = "backend_url"
        const val KEY_PLANNER_MODE = "planner_mode"
        const val KEY_DEMO_MODE = "demo_mode"
        const val KEY_DEMO_NAME = "demo_recipient_name"
        const val KEY_DEBUG = "show_debug"
        const val KEY_VOICE_LANG = "voice_language"
        const val KEY_SPEAK = "speak_replies"
    }
}
