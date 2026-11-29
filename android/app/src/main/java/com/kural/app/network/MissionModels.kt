package com.kural.app.network

import org.json.JSONArray
import org.json.JSONObject

/**
 * Backend "missions": the backend finds help, places phone calls (Exotel + Gemini Live) and messages
 * (WhatsApp via Adiyan). The tablet only starts a mission after the user confirms, then follows its progress.
 * Contract proposed to the backend agent in MemBannk "Kural E2E Progress" (checkpoint #59).
 */
data class HelpRequest(
    val problem: String,
    /** electrician | plumber | mechanic | other */
    val category: String,
    val address: String,
    val locale: String,
    val sessionId: String? = null,
) {
    fun toJson(): String = JSONObject()
        .put("problem", problem)
        .apply { sessionId?.let { put("session_id", it) } }
        .put("category", category)
        .put("location", JSONObject().put("address", address))
        .put("locale", locale)
        .toString()
}

data class CallPersonRequest(
    val relationship: String,
    val name: String,
    /** E.164, e.g. +919876543210. Sent only for this call, only after the user confirmed it. */
    val phone: String,
    val goal: String,
    val locale: String,
    val sessionId: String? = null,
) {
    fun toJson(): String = JSONObject()
        .put("relationship", relationship)
        .apply { sessionId?.let { put("session_id", it) } }
        .put("name", name)
        .put("phone", phone)
        .put("goal", goal)
        .put("locale", locale)
        .toString()
}

data class MissionStep(val at: String, val text: String)

/** One shop in the shortlist the user picks from (status "choosing"). The tablet never gets their numbers. */
data class MissionOption(
    val index: Int,
    val name: String,
    val distanceM: Int? = null,
    val rating: Double? = null,
    val openNow: Boolean? = null,
) {
    /** "Ramesh Electricals · 800 m · 4.6★ · open" for the card. */
    val label: String get() = listOfNotNull(
        name,
        distanceM?.let { if (it < 1000) "$it m" else "%.1f km".format(it / 1000.0) },
        rating?.let { "$it★" },
        when (openNow) { true -> "திறந்திருக்கு"; false -> "மூடியிருக்கு"; null -> null },
    ).joinToString(" · ")
}

data class MissionStatus(
    val missionId: String,
    /** searching | calling | messaging | waiting | done | failed (unknown values are kept as-is). */
    val status: String,
    val steps: List<MissionStep> = emptyList(),
    val resultSummary: String? = null,
    /** Short sentence in the user's language for Kural to say. */
    val spokenUpdate: String? = null,
    /** Present while [status] is "choosing". */
    val options: List<MissionOption> = emptyList(),
) {
    val finished: Boolean get() = status == "done" || status == "failed"
    val choosing: Boolean get() = status == "choosing" && options.isNotEmpty()

    companion object {
        /** Lenient: a missing optional field never fails the parse. Throws if mission_id is missing. */
        fun parse(json: String): MissionStatus {
            val o = JSONObject(json)
            val id = o.optString("mission_id").takeIf { it.isNotBlank() }
                ?: throw IllegalArgumentException("mission_id missing")
            val steps = (o.optJSONArray("steps") ?: JSONArray()).let { arr ->
                (0 until arr.length()).mapNotNull { i ->
                    when (val s = arr.opt(i)) {
                        is JSONObject -> MissionStep(s.optString("at"), s.optString("text")).takeIf { it.text.isNotBlank() }
                        is String -> MissionStep("", s).takeIf { s.isNotBlank() }
                        else -> null
                    }
                }
            }
            fun str(key: String) = o.optString(key).takeIf { !o.isNull(key) && it.isNotBlank() }
            val options = (o.optJSONArray("options") ?: JSONArray()).let { arr ->
                (0 until arr.length()).mapNotNull { i ->
                    val opt = arr.optJSONObject(i) ?: return@mapNotNull null
                    val name = opt.optString("name").takeIf { it.isNotBlank() } ?: return@mapNotNull null
                    MissionOption(
                        index = opt.optInt("index", i + 1),
                        name = name,
                        distanceM = if (opt.isNull("distance_m") || !opt.has("distance_m")) null else opt.optInt("distance_m"),
                        rating = if (opt.isNull("rating") || !opt.has("rating")) null else opt.optDouble("rating"),
                        openNow = if (opt.isNull("open_now") || !opt.has("open_now")) null else opt.optBoolean("open_now"),
                    )
                }
            }
            return MissionStatus(
                missionId = id,
                status = o.optString("status").ifBlank { "searching" }.lowercase(),
                steps = steps,
                resultSummary = str("result_summary"),
                spokenUpdate = str("spoken_update"),
                options = options,
            )
        }
    }
}

class MissionException(message: String, cause: Throwable? = null) : Exception(message, cause)

/** Seam between the tablet and the backend's mission endpoints (fakes in tests). */
interface MissionService {
    suspend fun startHelp(request: HelpRequest): MissionStatus
    suspend fun callPerson(request: CallPersonRequest): MissionStatus
    suspend fun status(missionId: String): MissionStatus

    /** The user's pick while "choosing": "1".."3", "auto" (Kural decides), or part of a name. */
    suspend fun choose(missionId: String, choice: String): MissionStatus
}
