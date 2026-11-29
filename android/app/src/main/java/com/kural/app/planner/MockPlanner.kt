package com.kural.app.planner

import com.kural.app.contacts.RelationshipId

/**
 * Deterministic on-device planner. Runs the whole Kural flow with no server and no LLM:
 * for demo mode, offline testing and unit tests. Keyword rules only; Gemini is the real planner.
 */
class MockPlanner : Planner {

    override suspend fun plan(text: String): PlannerOutcome =
        PlannerOutcome(plan = planFor(text), source = "device:mock", requestJson = null, rawResponse = null)

    fun planFor(text: String): Plan {
        val tokens = tokenize(text)
        val relationship = findRelationship(tokens)
        val actions = mutableListOf<PlannedAction>()
        val replies = mutableListOf<String>()

        helpPlan(text, tokens, relationship)?.let { return it }

        if (tokens.any { t -> PHOTO_WORDS.any { t.startsWith(it) } }) {
            val wantsSend = tokens.any { t -> SEND_WORDS.any { t.startsWith(it) } }
            if (relationship == null && wantsSend) {
                return clarify("யாருக்கு photo அனுப்பணும்? உதாரணம்: 'en paiyanukku'.")
            }
            actions += PlannedAction(ToolSpecs.CAPTURE_PHOTO, emptyMap())
            if (relationship != null) {
                actions += PlannedAction(ToolSpecs.SEND_PHOTO, mapOf("recipient" to relationship.id), true)
            }
            replies += "சரி. Photo எடுக்கிறேன்."
        } else if (relationship != null && tokens.any { t -> TELL_WORDS.any { t.startsWith(it) } }) {
            val message = extractMessage(text, relationship)
                ?: return clarify("என்ன message சொல்லணும்?")
            actions += PlannedAction(
                ToolSpecs.SHARE_TEXT, mapOf("recipient" to relationship.id, "text" to message), true,
            )
            replies += "சரி. Message தயார் பண்றேன்."
        }

        if (tokens.any { t -> REMIND_WORDS.any { t.startsWith(it) } }) {
            actions += PlannedAction(
                ToolSpecs.CREATE_REMINDER,
                mapOf("time" to extractTime(text, tokens), "text" to extractReminderText(text)),
            )
            replies += "சரி. Reminder set பண்றேன்."
        }

        val destination = extractDestination(text)
        if (destination != null) {
            actions += PlannedAction(ToolSpecs.NAVIGATE, mapOf("destination" to destination))
            replies += "சரி. வழி காட்டறேன்."
        } else {
            extractApp(text)?.let { app ->
                actions += PlannedAction(ToolSpecs.OPEN_APP, mapOf("app" to app))
                replies += "சரி. $app திறக்கிறேன்."
            }
        }

        if (actions.isEmpty()) {
            return clarify("மன்னிக்கவும், புரியல. 'Photo eduthu en paiyanukku anuppu' மாதிரி சொல்லுங்க.")
        }
        return Plan(actions.take(ToolSpecs.MAX_ACTIONS), replies.first())
    }

    /** "Pipe odanjiduchu" -> request_help(plumber); "en paiyanukku call pannu, puncture" -> call_contact(son). */
    private fun helpPlan(text: String, tokens: List<String>, relationship: RelationshipId?): Plan? {
        fun has(words: List<String>) = tokens.any { t -> words.any { t.startsWith(it) } }
        val category = when {
            has(PLUMBER_WORDS) -> "plumber"
            has(ELECTRICIAN_WORDS) -> "electrician"
            has(MECHANIC_WORDS) -> "mechanic"
            else -> null
        }
        val wantsCall = has(CALL_WORDS)
        val said = text.replace(Regex("^\\s*(?:kural|குரல்)[,\\s]*", RegexOption.IGNORE_CASE), "").trim().trimEnd('.', '!')
        if (relationship != null && (wantsCall || category == "mechanic")) {
            return Plan(
                listOf(PlannedAction(ToolSpecs.CALL_CONTACT, mapOf("recipient" to relationship.id, "purpose" to said), true)),
                "சரி. Call பண்ண தயார் பண்றேன்.",
            )
        }
        if (category == null) return null
        return Plan(
            listOf(PlannedAction(ToolSpecs.REQUEST_HELP, mapOf("problem" to said, "category" to category), true)),
            "சரி. உதவிக்கு ஆள் தேடறேன்.",
        )
    }

    private fun clarify(question: String) = Plan(emptyList(), question, clarification = question)

    private fun tokenize(text: String): List<String> =
        text.lowercase()
            .split(Regex("[\\s,.!?;:\"]+"))
            .map { it.removeSuffix("'s").removeSuffix("’s") }
            .filter { it.isNotBlank() && it != "kural" && it != "குரல்" }

    private fun findRelationship(tokens: List<String>): RelationshipId? =
        RELATIONSHIP_ALIASES.entries.firstOrNull { (_, alias) ->
            tokens.any { t -> alias.exact.contains(t) || alias.prefixes.any { t.startsWith(it) } }
        }?.key

    private fun extractMessage(text: String, relationship: RelationshipId): String? {
        val alias = RELATIONSHIP_ALIASES.getValue(relationship)
        val words = (alias.exact + alias.prefixes).joinToString("|") { Regex.escape(it) }
        val match = Regex(
            "(?:my\\s+|en\\s+|என்\\s+|mere\\s+|meri\\s+)?(?:$words)\\S*\\s+(?:that\\s+)?(.+)$",
            RegexOption.IGNORE_CASE,
        ).find(text) ?: return null
        return match.groupValues[1]
            .replace(Regex("^(?:kitta|கிட்ட|ko|se)\\s+", RegexOption.IGNORE_CASE), "")
            .replace(
                Regex("\\s*(?:nu|nnu|ன்னு|endru)?\\s*(?:sollu|solli|சொல்லு|bata do|batao|bolo)\\s*[.!]?$",
                    RegexOption.IGNORE_CASE),
                "",
            )
            .trim().trimEnd('.', '!')
            .takeIf { it.isNotBlank() }
    }

    private fun extractTime(text: String, tokens: List<String>): String {
        Regex("\\bin\\s+(\\d{1,3})\\s*(minutes?|mins?|hours?|hrs?)\\b", RegexOption.IGNORE_CASE)
            .find(text)?.let { m ->
                val unit = if (m.groupValues[2].lowercase().startsWith("h")) "hours" else "minutes"
                return "in ${m.groupValues[1]} $unit"
            }
        val clock = Regex(
            "(?:\\bat\\s+)?\\b(\\d{1,2})(?:[:.](\\d{2}))?\\s*(am|pm|mani|மணி|baje)?",
            RegexOption.IGNORE_CASE,
        ).find(text) ?: return "in 10 minutes"
        var hour = clock.groupValues[1].toInt()
        val minute = clock.groupValues[2].ifEmpty { "0" }.toInt()
        when (clock.groupValues[3].lowercase()) {
            "pm" -> if (hour < 12) hour += 12
            "am" -> if (hour == 12) hour = 0
        }
        if (hour > 23 || minute > 59) return "in 10 minutes"
        val day = if (tokens.any { it in TOMORROW_WORDS }) "tomorrow " else ""
        return "%s%02d:%02d".format(day, hour, minute)
    }

    private fun extractReminderText(text: String): String {
        val match = Regex("remind(?:er)?\\s+(?:me\\s+)?(?:to\\s+)?(.+?)(?:\\s+and\\s+open\\b.*)?$",
            RegexOption.IGNORE_CASE).find(text)
        val raw = match?.groupValues?.get(1) ?: text
        return raw
            .replace(Regex("\\b(?:tomorrow|today)\\b", RegexOption.IGNORE_CASE), "")
            .replace(Regex("\\bat\\s+\\d{1,2}(?:[:.]\\d{2})?\\s*(?:am|pm)?", RegexOption.IGNORE_CASE), "")
            .replace(Regex("\\bin\\s+\\d{1,3}\\s*(?:minutes?|mins?|hours?|hrs?)\\b", RegexOption.IGNORE_CASE), "")
            .replace(Regex("^\\s*kural[,\\s]*", RegexOption.IGNORE_CASE), "")
            .replace(Regex("\\s+"), " ")
            .trim().trimEnd('.', '!')
            .replaceFirstChar { it.uppercase() }
            .ifBlank { "Reminder" }
    }

    private fun extractDestination(text: String): String? =
        Regex("(?:go to|navigate to|take me to|directions to|route to|way to)\\s+(.+?)(?:\\s+and\\s+.*)?[.!]?$",
            RegexOption.IGNORE_CASE).find(text)?.groupValues?.get(1)?.trim()?.takeIf { it.isNotBlank() }

    private fun extractApp(text: String): String? {
        val english = Regex("(?:open|launch|start)\\s+([\\p{L}\\p{N} ]+?)(?:\\s+app)?(?:\\s+and\\b.*)?[.!]?$",
            RegexOption.IGNORE_CASE).find(text)
        val tanglish = Regex("([\\p{L}\\p{N}]+)\\s+(?:open|thira|திற|kholo)", RegexOption.IGNORE_CASE).find(text)
        val name = (english ?: tanglish)?.groupValues?.get(1)?.trim() ?: return null
        if (name.equals("kural", ignoreCase = true)) return null
        return name.split(" ").joinToString(" ") { w -> w.replaceFirstChar { it.uppercase() } }
    }

    private class Aliases(val exact: Set<String>, val prefixes: List<String>)

    private companion object {
        val PHOTO_WORDS = listOf("photo", "foto", "photu", "pic", "selfie", "படம", "போட்டோ", "फोटो", "तस्वीर")
        val SEND_WORDS = listOf("anupp", "send", "bhej", "அனுப்ப", "share")
        val TELL_WORDS = listOf("tell", "sollu", "solli", "சொல்ல", "bata", "bol", "message", "msg")
        val REMIND_WORDS = listOf("remind", "ninaivu", "நினைவு", "yaad", "alarm")
        val PLUMBER_WORDS = listOf("pipe", "kuzhaai", "kuzhai", "குழாய", "leak", "tap", "plumb", "thanni", "தண்ணி", "पाइप", "nal")
        val ELECTRICIAN_WORDS = listOf("current", "கரண்ட", "electric", "fan", "light", "switch", "short", "power", "மின", "बिजली", "wiring")
        val MECHANIC_WORDS = listOf("puncture", "panchar", "tyre", "tire", "mechanic", "vandi", "வண்டி", "பஞ்சர", "breakdown")
        val CALL_WORDS = listOf("call", "kooppidu", "koopidu", "கூப்பிடு", "ring", "phone")
        val TOMORROW_WORDS = setOf("tomorrow", "naalai", "naale", "நாளை", "kal")

        // Order matters: the first relationship found wins.
        val RELATIONSHIP_ALIASES: Map<RelationshipId, Aliases> = linkedMapOf(
            RelationshipId.SON to Aliases(
                setOf("son", "beta", "bete", "sonku", "sonukku"),
                listOf("paiyan", "pullai", "magan", "மகன", "பையன", "beteko"),
            ),
            RelationshipId.DAUGHTER to Aliases(
                setOf("daughter", "beti"),
                listOf("ponnu", "magal", "மகள", "பொண்ணு", "betiko"),
            ),
            RelationshipId.MOTHER to Aliases(setOf("mother", "mom", "mummy", "maa"), listOf("amma", "அம்மா")),
            RelationshipId.FATHER to Aliases(setOf("father", "dad", "daddy", "papa"), listOf("appa", "அப்பா")),
            RelationshipId.WIFE to Aliases(setOf("wife", "patni"), listOf("manaivi", "மனைவி", "wifek")),
            RelationshipId.HUSBAND to Aliases(setOf("husband", "pati"), listOf("kanavar", "கணவர", "husbandk")),
            RelationshipId.DOCTOR to Aliases(emptySet(), listOf("doctor", "டாக்டர", "daktar")),
            RelationshipId.EMERGENCY_CONTACT to Aliases(emptySet(), listOf("emergency")),
        )
    }
}
