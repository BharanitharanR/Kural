package com.kural.app

import com.kural.app.debug.KuralLog
import com.kural.app.debug.TraceLog
import com.kural.app.debug.TraceStage
import com.kural.app.planner.ActionValidator
import com.kural.app.planner.Plan
import com.kural.app.planner.Planner
import com.kural.app.planner.PlannerException
import com.kural.app.planner.ToolSpecs
import com.kural.app.planner.ValidationResult
import com.kural.app.tools.ConfirmationGate
import com.kural.app.tools.PhoneTool
import com.kural.app.tools.RouterEvent
import com.kural.app.tools.RunOutcome
import com.kural.app.tools.ToolResult
import com.kural.app.tools.ToolRouter

sealed class EngineOutcome {
    data class Ran(val outcome: RunOutcome) : EngineOutcome()
    data class Clarification(val question: String) : EngineOutcome()
    data class Rejected(val reason: String, val userMessage: String = "") : EngineOutcome()
    data class PlannerFailed(val message: String) : EngineOutcome()
}

/**
 * VOICE/TEXT → UNDERSTAND (planner) → PLAN (validate) → CONFIRM → ACT (router) → REPORT (say).
 * Voice and typed input both enter through [handle]; nothing here depends on Android.
 */
class KuralEngine(
    private val planner: () -> Planner,
    private val validator: ActionValidator,
    tools: List<PhoneTool>,
    gate: ConfirmationGate,
    private val trace: TraceLog,
    private val say: (String) -> Unit,
) {
    private val router = ToolRouter(tools, gate, ::onRouterEvent)

    /** The send_photo confirmation already says "Photo எடுத்துட்டேன்", so don't say it twice. */
    private var quietCapture = false

    suspend fun handle(text: String): EngineOutcome {
        trace.add(TraceStage.USER_INPUT, text)
        val activePlanner = planner()

        KuralLog.event("planner_started", "chars" to text.length)
        val outcome = try {
            activePlanner.plan(text)
        } catch (e: PlannerException) {
            KuralLog.event("planner_failed", "error" to e.message?.substringBefore(" at "))
            trace.add(TraceStage.ERROR, e.message ?: "planner failed")
            say("மன்னிக்கவும், இப்போ புரிஞ்சுக்க முடியல. கொஞ்ச நேரம் கழிச்சு மறுபடி சொல்லுங்க.")
            return EngineOutcome.PlannerFailed(e.message ?: "planner failed")
        }
        KuralLog.event("planner_completed", "source" to outcome.source, "actions" to outcome.plan.actions.size)
        trace.add(TraceStage.PLANNER_REQUEST, outcome.requestJson ?: "(on-device planner: ${outcome.source})")
        trace.add(TraceStage.LLM_RESPONSE, outcome.rawResponse ?: outcome.plan.toString())

        outcome.plan.clarification?.let { question ->
            say(question)
            return EngineOutcome.Clarification(question)
        }
        return runPlan(outcome.plan, speakPlannerReply = true)
    }

    /**
     * Validates and runs a plan from any planner, including tool calls streamed by Gemini Live.
     * [speakPlannerReply] is false for Live, where Gemini speaks for itself.
     */
    suspend fun runPlan(plan: Plan, speakPlannerReply: Boolean): EngineOutcome {
        val actions = when (val result = validator.validate(plan)) {
            is ValidationResult.Invalid -> {
                trace.add(TraceStage.ERROR, "Plan rejected: ${result.reason}")
                KuralLog.event("plan_rejected", "reason" to result.reason.substringBefore(':'))
                say(result.userMessage)
                return EngineOutcome.Rejected(result.reason, result.userMessage)
            }
            is ValidationResult.Valid -> result.actions
        }
        trace.add(
            TraceStage.VALIDATED_PLAN,
            actions.joinToString("\n") { a ->
                "${a.tool}(${a.arguments.entries.joinToString { "${it.key}=${it.value}" }})" +
                    if (a.requiresConfirmation) "  [confirm]" else ""
            },
        )

        if (speakPlannerReply && plan.spokenResponse.isNotBlank()) say(plan.spokenResponse)
        quietCapture = actions.any { it.tool == ToolSpecs.SEND_PHOTO }
        return EngineOutcome.Ran(router.run(actions))
    }

    private fun onRouterEvent(event: RouterEvent) {
        when (event) {
            is RouterEvent.ToolStarted -> {
                KuralLog.event("tool_started", "tool" to event.tool)
                trace.add(TraceStage.TOOL_EXECUTION, event.tool)
            }
            is RouterEvent.ConfirmationRequested -> {
                KuralLog.event("confirmation_requested", "tool" to event.tool)
                trace.add(TraceStage.CONFIRMATION, "${event.tool}: ${event.request.message}")
                say(event.request.message)
            }
            is RouterEvent.Cancelled -> {
                KuralLog.event("tool_cancelled", "tool" to event.tool)
                trace.add(TraceStage.TOOL_RESULT, "${event.tool}: cancelled by user")
                say("சரி, அனுப்பல.")
            }
            is RouterEvent.ToolFinished -> when (val result = event.result) {
                is ToolResult.Success -> {
                    KuralLog.event("tool_completed", "tool" to event.tool)
                    trace.add(TraceStage.TOOL_RESULT, "${event.tool}: ${result.message}")
                    if (!(quietCapture && event.tool == ToolSpecs.CAPTURE_PHOTO)) say(result.message)
                }
                is ToolResult.Error -> {
                    KuralLog.event("tool_failed", "tool" to event.tool)
                    trace.add(TraceStage.TOOL_RESULT, "${event.tool}: ERROR ${result.message}")
                    say(result.message)
                }
                is ToolResult.RequiresConfirmation ->
                    trace.add(TraceStage.TOOL_RESULT, "${event.tool}: needs confirmation")
            }
        }
    }
}
