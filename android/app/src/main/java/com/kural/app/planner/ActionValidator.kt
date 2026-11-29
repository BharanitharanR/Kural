package com.kural.app.planner

import com.kural.app.contacts.RelationshipId

/**
 * Phone-side safety policy. The planner proposes; this decides.
 * A planner's `requires_confirmation: false` can never switch confirmation off for these tools.
 */
object ConfirmationPolicy {
    val SENSITIVE_TOOLS = setOf(
        "send_photo", "share_text", "send_message", "call_contact",
        // Changing who "my son" is, or turning demo mode off, changes where future photos go.
        "save_contact", "remove_contact", "set_setting", "set_wake_word",
        // These reach strangers: the backend phones and messages people on the user's behalf.
        "set_home_address", "request_help",
    )

    fun requiresConfirmation(tool: String, plannerSaid: Boolean): Boolean =
        tool in SENSITIVE_TOOLS || plannerSaid
}

/**
 * Checks a plan against [ToolSpecs] and the user's relationship book before anything runs.
 * One bad action rejects the whole plan: Kural never runs half of a plan it doesn't understand.
 */
class ActionValidator(
    private val configuredRelationships: () -> Set<String>,
    /** True when a photo from an earlier step of the same conversation is waiting (Gemini Live sends steps one by one). */
    private val photoAlreadyCaptured: () -> Boolean = { false },
) {

    fun validate(plan: Plan): ValidationResult {
        if (plan.actions.size > ToolSpecs.MAX_ACTIONS) {
            return invalid("too_many_actions:${plan.actions.size}")
        }
        val configured = configuredRelationships()
        val validated = mutableListOf<ValidatedAction>()
        var photoCaptured = photoAlreadyCaptured()

        for ((index, action) in plan.actions.withIndex()) {
            val expected = ToolSpecs.arguments[action.tool]
                ?: return invalid("unknown_tool:${action.tool}")

            // Keys starting with "_" are reserved for the phone (e.g. "_confirmed").
            val args = action.arguments.filterKeys { !it.startsWith("_") }
            if (!args.keys.containsAll(expected) || !ToolSpecs.allowedArguments(action.tool).containsAll(args.keys)) {
                return invalid("bad_arguments:${action.tool}:${args.keys.sorted()}")
            }
            for ((key, value) in args) {
                if (value.isBlank()) return invalid("empty_argument:${action.tool}.$key")
                if (value.length > ToolSpecs.MAX_ARGUMENT_LENGTH) {
                    return invalid("argument_too_long:${action.tool}.$key")
                }
                if (value.any { it.isISOControl() && it != '\n' }) {
                    return invalid("control_characters:${action.tool}.$key")
                }
            }

            args["recipient"]?.let { recipient ->
                val id = RelationshipId.fromId(recipient)
                    ?: return invalid("unknown_relationship:$recipient")
                if (id.id !in configured) {
                    return ValidationResult.Invalid(
                        reason = "recipient_not_configured:${id.id}",
                        userMessage = "உங்க ${id.tamilLabel} contact இன்னும் சேர்க்கல. " +
                            "Setup-ல ${id.englishLabel} number சேர்த்துடுங்க.",
                    )
                }
            }

            args["relationship"]?.let { rel ->
                if (RelationshipId.fromId(rel) == null) return invalid("unknown_relationship:$rel")
            }
            if (action.tool == ToolSpecs.SET_SETTING && args["setting"]?.trim()?.lowercase() !in ToolSpecs.VOICE_SETTINGS) {
                return invalid("setting_not_voice_changeable:${args["setting"]}")
            }

            if (action.tool == ToolSpecs.CAPTURE_PHOTO) photoCaptured = true
            if (action.tool == ToolSpecs.SEND_PHOTO && !photoCaptured) {
                return invalid("send_photo_without_capture:step_$index")
            }

            validated += ValidatedAction(
                tool = action.tool,
                arguments = args.mapValues { it.value.trim() },
                requiresConfirmation = ConfirmationPolicy.requiresConfirmation(
                    action.tool, action.requiresConfirmation,
                ),
            )
        }
        return ValidationResult.Valid(validated)
    }

    private fun invalid(reason: String) = ValidationResult.Invalid(
        reason = reason,
        userMessage = "மன்னிக்கவும், புரியல. இன்னொரு தடவை சொல்லுங்க.",
    )
}
