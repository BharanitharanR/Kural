package com.kural.app.planner

/** The only tools Kural knows. Anything else in a plan is rejected. */
object ToolSpecs {
    const val CAPTURE_PHOTO = "capture_photo"
    const val SEND_PHOTO = "send_photo"
    const val CREATE_REMINDER = "create_reminder"
    const val OPEN_APP = "open_app"
    const val NAVIGATE = "navigate"
    const val SHARE_TEXT = "share_text"

    // Voice set-up: the user configures Kural by talking instead of typing.
    const val SAVE_CONTACT = "save_contact"
    const val REMOVE_CONTACT = "remove_contact"
    const val LIST_CONTACTS = "list_contacts"
    const val SET_SETTING = "set_setting"

    /** Required argument keys for each tool. Missing keys reject the plan. */
    val arguments: Map<String, Set<String>> = mapOf(
        CAPTURE_PHOTO to emptySet(),
        SEND_PHOTO to setOf("recipient"),
        CREATE_REMINDER to setOf("time", "text"),
        OPEN_APP to setOf("app"),
        NAVIGATE to setOf("destination"),
        SHARE_TEXT to setOf("recipient", "text"),
        SAVE_CONTACT to setOf("relationship", "name"),
        REMOVE_CONTACT to setOf("relationship"),
        LIST_CONTACTS to emptySet(),
        SET_SETTING to setOf("setting", "value"),
    )

    /** Keys a tool may take in addition to [arguments]. Anything else rejects the plan. */
    val optionalArguments: Map<String, Set<String>> = mapOf(
        SAVE_CONTACT to setOf("phone"),
    )

    fun allowedArguments(tool: String): Set<String> =
        arguments[tool].orEmpty() + optionalArguments[tool].orEmpty()

    /** Settings that can be changed by voice, and nothing else. */
    val VOICE_SETTINGS = setOf("speak_replies", "demo_mode")

    val names: Set<String> get() = arguments.keys

    const val MAX_ACTIONS = 5
    const val MAX_ARGUMENT_LENGTH = 500
}

/** A step as proposed by a planner (server or on-device). Not trusted. */
data class PlannedAction(
    val tool: String,
    val arguments: Map<String, String>,
    val requiresConfirmation: Boolean = false,
)

/** A planner's answer to one request. Not trusted. */
data class Plan(
    val actions: List<PlannedAction>,
    val spokenResponse: String,
    val clarification: String? = null,
)

/** A step that passed [ActionValidator]; confirmation is decided by [ConfirmationPolicy]. */
data class ValidatedAction(
    val tool: String,
    val arguments: Map<String, String>,
    val requiresConfirmation: Boolean,
)

sealed class ValidationResult {
    data class Valid(val actions: List<ValidatedAction>) : ValidationResult()

    /** [reason] is for the debug panel and logs; [userMessage] is what Kural says. */
    data class Invalid(val reason: String, val userMessage: String) : ValidationResult()
}
