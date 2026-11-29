package com.kural.app.planner

/** Turns what the user said into a [Plan]. The server and the on-device mock both implement it. */
interface Planner {
    suspend fun plan(text: String): PlannerOutcome
}

/** [requestJson] and [rawResponse] feed the debug panel; they never contain phone numbers. */
data class PlannerOutcome(
    val plan: Plan,
    val source: String,
    val requestJson: String? = null,
    val rawResponse: String? = null,
)

class PlannerException(message: String, cause: Throwable? = null) : Exception(message, cause)
