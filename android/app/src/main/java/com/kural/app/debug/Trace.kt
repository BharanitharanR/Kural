package com.kural.app.debug

import android.util.Log
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.update

/** The pipeline stages shown in the developer panel, in order. */
enum class TraceStage(val label: String) {
    USER_INPUT("User input"),
    PLANNER_REQUEST("Planner request"),
    LLM_RESPONSE("LLM response"),
    VALIDATED_PLAN("Validated action plan"),
    CONFIRMATION("Confirmation"),
    TOOL_EXECUTION("Tool execution"),
    TOOL_RESULT("Tool result"),
    ERROR("Error"),
}

data class TraceEntry(val stage: TraceStage, val detail: String, val atMillis: Long = System.currentTimeMillis())

/** Developer-panel trace for the current and recent requests. Phone numbers are masked on the way in. */
class TraceLog(private val maxEntries: Int = 200) {
    private val _entries = MutableStateFlow<List<TraceEntry>>(emptyList())
    val entries: StateFlow<List<TraceEntry>> = _entries.asStateFlow()

    fun add(stage: TraceStage, detail: String) {
        _entries.update { (it + TraceEntry(stage, Privacy.maskPhones(detail))).takeLast(maxEntries) }
    }

    fun clear() = _entries.update { emptyList() }
}

object Privacy {
    private val PHONE = Regex("\\+?\\d[\\d\\s-]{6,}\\d")

    /** "+91 98765 43210" -> "+•• ••••• •••10". Keeps the last two digits only. */
    fun maskPhones(text: String): String = PHONE.replace(text) { m ->
        val digits = m.value.count { it.isDigit() }
        // Phone numbers have 10+ digits; dates like 2026-11-29 (8) are left alone.
        if (digits < 10) return@replace m.value
        var seen = 0
        m.value.map { c ->
            if (c.isDigit()) {
                seen++
                if (seen > digits - 2) c else '•'
            } else c
        }.joinToString("")
    }
}

/**
 * Structured events only. Never logs API keys, phone numbers, message text or image data.
 * Fields are short identifiers (tool names, counts, sources, error classes).
 */
object KuralLog {
    private const val TAG = "Kural"

    fun event(name: String, vararg fields: Pair<String, Any?>) {
        val line = buildString {
            append("event=").append(name)
            fields.forEach { (k, v) -> append(' ').append(k).append('=').append(v) }
        }
        runCatching { Log.i(TAG, line) }
    }
}
