package com.kural.app.network

import com.kural.app.planner.Plan
import com.kural.app.planner.PlannedAction
import com.kural.app.planner.PlannerException
import org.json.JSONArray
import org.json.JSONException
import org.json.JSONObject

/**
 * Body of POST /v1/plan, matching the backend's PlanRequest (github.com/BharanitharanR/Kural, backend/app/schemas.py):
 * `text`, `language`, `relationships` ({id: name}), `locale`. Names only, never phone numbers.
 * `context.now` is extra (ignored by the current backend) so a planner can resolve "tomorrow at 7".
 */
data class PlanRequest(
    val text: String,
    val relationshipNames: Map<String, String>,
    val now: String,
    val language: String? = null,
    val locale: String = "ta-IN",
    val provider: String? = null,
    /** Stable per-install id: lets the backend link "when are they coming?" to this tablet's last mission. */
    val sessionId: String? = null,
) {
    fun toJson(): String = JSONObject().apply {
        put("text", text)
        sessionId?.let { put("session_id", it) }
        language?.let { put("language", it) }
        put("relationships", JSONObject(relationshipNames))
        put("locale", locale)
        put("context", JSONObject().put("now", now))
        provider?.let { put("provider", it) }
    }.toString()
}

/**
 * Parses the server's plan. Accepts the backend's field names (`name`, `needs_clarification`, `clarification_question`)
 * and the original contract's (`tool`, `clarification`). Argument aliases are mapped to Kural's canonical names here;
 * anything still unexpected is left in place so [com.kural.app.planner.ActionValidator] rejects the plan.
 */
object PlanResponseParser {

    fun parse(body: String): Plan = try {
        val root = JSONObject(body)
        val actionsJson = root.optJSONArray("actions") ?: JSONArray()
        val actions = (0 until actionsJson.length()).map { i ->
            val action = actionsJson.getJSONObject(i)
            val tool = (action.opt("name") ?: action.opt("tool")) as? String
                ?: throw PlannerException("action $i: name is not a string")
            val argsJson = action.optJSONObject("arguments") ?: JSONObject()
            val raw = argsJson.keys().asSequence().associateWith { key -> stringValue(argsJson.get(key), i, key) }
            PlannedAction(tool, ArgumentAliases.normalize(tool, raw), action.optBoolean("requires_confirmation", false))
        }
        val clarification = when {
            root.optBoolean("needs_clarification") ->
                root.optString("clarification_question").takeIf { it.isNotBlank() && it != "null" }
                    ?: root.optString("spoken_response").ifBlank { "மறுபடி சொல்லுங்க." }
            else -> root.optString("clarification", "").takeIf { it.isNotBlank() && it != "null" }
        }
        if (root.optJSONArray("actions") == null && clarification == null) {
            throw PlannerException("response has no actions and no clarification")
        }
        Plan(actions = actions, spokenResponse = root.optString("spoken_response", ""), clarification = clarification)
    } catch (e: JSONException) {
        throw PlannerException("response is not valid plan JSON", e)
    }

    /** Strings as-is; numbers and booleans as text; objects, arrays and null are malformed. */
    private fun stringValue(value: Any?, index: Int, key: String): String = when (value) {
        is String -> value
        is Number, is Boolean -> value.toString()
        else -> throw PlannerException("action $index: argument '$key' is not a plain value")
    }
}

/** Maps the argument names an LLM planner commonly uses onto Kural's tool schema. */
object ArgumentAliases {
    private val RECIPIENT = listOf("recipient", "recipient_relationship", "relationship", "to")
    private val ALIASES: Map<String, Map<String, List<String>>> = mapOf(
        "send_photo" to mapOf("recipient" to RECIPIENT),
        "share_text" to mapOf("recipient" to RECIPIENT, "text" to listOf("text", "message", "content", "body")),
        "create_reminder" to mapOf(
            "time" to listOf("time", "when", "datetime", "date_time", "remind_at", "at", "reminder_time"),
            "text" to listOf("text", "message", "title", "reminder", "task", "note"),
        ),
        "open_app" to mapOf("app" to listOf("app", "app_name", "application", "name", "package_label")),
        "navigate" to mapOf("destination" to listOf("destination", "place", "location", "query", "address")),
    )

    /** Purely descriptive fields some planners add; safe to drop because Kural ignores them. */
    private val IGNORABLE: Map<String, Set<String>> = mapOf(
        "capture_photo" to setOf("purpose", "reason", "camera", "note"),
    )

    fun normalize(tool: String, args: Map<String, String>): Map<String, String> {
        val ignorable = IGNORABLE[tool].orEmpty()
        val aliases = ALIASES[tool].orEmpty()
        val out = mutableMapOf<String, String>()
        val used = mutableSetOf<String>()
        aliases.forEach { (canonical, names) ->
            names.firstOrNull { args.containsKey(it) }?.let { name ->
                out[canonical] = args.getValue(name)
                used += names.filter { args.containsKey(it) && args[it] == args[name] }
            }
        }
        args.forEach { (k, v) ->
            if (k in used || k in ignorable) return@forEach
            // Kural always sends the photo it just took; any other photo source is rejected.
            if (tool == "send_photo" && k == "photo_source" && v == "latest_capture") return@forEach
            out[k] = v // unknown: kept, so the validator rejects the plan
        }
        return out
    }
}
