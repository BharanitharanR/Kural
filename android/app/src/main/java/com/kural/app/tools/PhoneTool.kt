package com.kural.app.tools

/** One phone capability. Planners name tools; only the phone executes them. */
interface PhoneTool {

    val name: String

    suspend fun execute(arguments: Map<String, String>): ToolResult

    /** Problems to report before asking the user anything (e.g. a misheard phone number). Null if fine. */
    fun precheck(arguments: Map<String, String>): String? = null

    /** What Kural asks before running this tool when the policy demands confirmation. */
    fun confirmationFor(arguments: Map<String, String>): ConfirmationRequest =
        ConfirmationRequest(tool = name, message = "இதை செய்யட்டுமா?")
}

sealed class ToolResult {

    data class Success(
        val message: String
    ) : ToolResult()

    data class RequiresConfirmation(
        val message: String
    ) : ToolResult()

    data class Error(
        val message: String
    ) : ToolResult()
}

/** Shown as a card with big SEND / CANCEL buttons; also answerable by voice. */
data class ConfirmationRequest(
    val tool: String,
    val message: String,
    val recipientName: String? = null,
    val photoUri: String? = null,
    val confirmLabel: String = "அனுப்பு",
)

/** Key the router adds after the user said yes. The validator strips "_" keys from planner output. */
const val CONFIRMED_ARGUMENT = "_confirmed"

fun Map<String, String>.isConfirmed(): Boolean = this[CONFIRMED_ARGUMENT] == "true"
