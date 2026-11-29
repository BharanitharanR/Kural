package com.kural.app.tools

import com.kural.app.planner.ToolSpecs
import com.kural.app.planner.ValidatedAction
import kotlinx.coroutines.CancellationException

/** Asks the user. Returns true only on an explicit yes. */
fun interface ConfirmationGate {
    suspend fun confirm(request: ConfirmationRequest): Boolean
}

sealed class RouterEvent {
    data class ToolStarted(val tool: String) : RouterEvent()
    data class ConfirmationRequested(val tool: String, val request: ConfirmationRequest) : RouterEvent()
    data class ToolFinished(val tool: String, val result: ToolResult) : RouterEvent()
    data class Cancelled(val tool: String) : RouterEvent()
}

sealed class RunOutcome {
    data class Completed(val results: List<Pair<String, ToolResult>>) : RunOutcome()
    /** [results] are the steps that finished before the user said no. */
    data class Cancelled(val atTool: String, val results: List<Pair<String, ToolResult>> = emptyList()) : RunOutcome()
    /** [results] include the failing step's error last. */
    data class Failed(val atTool: String, val message: String, val results: List<Pair<String, ToolResult>> = emptyList()) : RunOutcome()
}

/**
 * Runs validated actions one at a time, in order. Stops at the first error or "no".
 * Sensitive tools never run without the user's yes, whatever the planner said.
 */
class ToolRouter(
    tools: List<PhoneTool>,
    private val gate: ConfirmationGate,
    private val onEvent: (RouterEvent) -> Unit = {},
) {
    private val tools: Map<String, PhoneTool> = tools.associateBy { it.name }

    init {
        val unknown = this.tools.keys - ToolSpecs.names
        require(unknown.isEmpty()) { "Tools not in ToolSpecs: $unknown" }
    }

    suspend fun run(actions: List<ValidatedAction>): RunOutcome {
        val results = mutableListOf<Pair<String, ToolResult>>()
        for (action in actions) {
            val tool = tools[action.tool]
                ?: return fail(action.tool, "Kural-க்கு '${action.tool}' செய்ய தெரியாது.", results)

            // Never let a planner smuggle in the confirmation flag.
            val args = action.arguments.filterKeys { !it.startsWith("_") }

            var result = if (action.requiresConfirmation) {
                askThenRun(tool, args) ?: return cancelled(action.tool, results)
            } else {
                runTool(tool, args)
            }

            // A tool can still demand a yes the policy didn't foresee.
            if (result is ToolResult.RequiresConfirmation) {
                result = askThenRun(tool, args, result.message) ?: return cancelled(action.tool, results)
            }

            results += action.tool to result
            if (result is ToolResult.Error) return RunOutcome.Failed(action.tool, result.message, results.toList())
            if (result is ToolResult.RequiresConfirmation) {
                return fail(action.tool, "Confirmation was not accepted by ${action.tool}.", results)
            }
        }
        return RunOutcome.Completed(results)
    }

    private suspend fun askThenRun(
        tool: PhoneTool,
        args: Map<String, String>,
        overrideMessage: String? = null,
    ): ToolResult? {
        tool.precheck(args)?.let { problem ->
            onEvent(RouterEvent.ToolFinished(tool.name, ToolResult.Error(problem)))
            return ToolResult.Error(problem)
        }
        val base = tool.confirmationFor(args)
        val request = if (overrideMessage != null) base.copy(message = overrideMessage) else base
        onEvent(RouterEvent.ConfirmationRequested(tool.name, request))
        if (!gate.confirm(request)) return null
        return runTool(tool, args + (CONFIRMED_ARGUMENT to "true"))
    }

    private suspend fun runTool(tool: PhoneTool, args: Map<String, String>): ToolResult {
        onEvent(RouterEvent.ToolStarted(tool.name))
        val result = try {
            tool.execute(args)
        } catch (e: CancellationException) {
            throw e
        } catch (e: Exception) {
            ToolResult.Error("${tool.name} failed: ${e.message ?: e.javaClass.simpleName}")
        }
        onEvent(RouterEvent.ToolFinished(tool.name, result))
        return result
    }

    private fun cancelled(tool: String, results: List<Pair<String, ToolResult>>): RunOutcome {
        onEvent(RouterEvent.Cancelled(tool))
        return RunOutcome.Cancelled(tool, results.toList())
    }

    private fun fail(tool: String, message: String, results: List<Pair<String, ToolResult>>): RunOutcome {
        onEvent(RouterEvent.ToolFinished(tool, ToolResult.Error(message)))
        return RunOutcome.Failed(tool, message, results.toList())
    }
}
