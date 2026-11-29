package com.kural.app.planner

import com.kural.app.network.KuralApi
import com.kural.app.network.PlanRequest
import com.kural.app.network.PlanResponseParser
import java.time.OffsetDateTime
import java.time.format.DateTimeFormatter

/** Asks the planner server. [useServerMock] sets provider=mock so the plan is deterministic. */
class RemotePlanner(
    private val api: KuralApi,
    private val relationshipNames: () -> Map<String, String>,
    private val useServerMock: () -> Boolean,
    private val locale: () -> String = { "ta-IN" },
    private val now: () -> OffsetDateTime = { OffsetDateTime.now() },
    private val sessionId: () -> String? = { null },
) : Planner {

    override suspend fun plan(text: String): PlannerOutcome {
        val mock = useServerMock()
        val request = PlanRequest(
            text = text,
            relationshipNames = relationshipNames(),
            now = now().withNano(0).format(DateTimeFormatter.ISO_OFFSET_DATE_TIME),
            locale = locale(),
            provider = if (mock) "mock" else null,
            sessionId = sessionId(),
        )
        val call = api.plan(request)
        return PlannerOutcome(
            plan = PlanResponseParser.parse(call.responseJson),
            source = if (mock) "server:mock" else "server",
            requestJson = call.requestJson,
            rawResponse = call.responseJson,
        )
    }
}
