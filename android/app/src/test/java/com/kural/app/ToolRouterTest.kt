package com.kural.app

import com.kural.app.planner.ValidatedAction
import com.kural.app.tools.PhoneTool
import com.kural.app.tools.RouterEvent
import com.kural.app.tools.RunOutcome
import com.kural.app.tools.ToolResult
import com.kural.app.tools.ToolRouter
import com.kural.app.tools.isConfirmed
import kotlinx.coroutines.test.runTest
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

class ToolRouterTest {

    private class Recorder(override val name: String, private val result: (Map<String, String>) -> ToolResult) : PhoneTool {
        val calls = mutableListOf<Map<String, String>>()
        override suspend fun execute(arguments: Map<String, String>): ToolResult { calls += arguments; return result(arguments) }
    }

    @Test fun runsInOrderAndReports() = runTest {
        val order = mutableListOf<String>()
        val a = Recorder("open_app") { order += "open_app"; ToolResult.Success("a") }
        val b = Recorder("navigate") { order += "navigate"; ToolResult.Success("b") }
        val events = mutableListOf<RouterEvent>()
        val outcome = ToolRouter(listOf(a, b), RecordingGate(true), { events += it }).run(listOf(
            ValidatedAction("open_app", mapOf("app" to "x"), false),
            ValidatedAction("navigate", mapOf("destination" to "y"), false),
        ))
        assertEquals(listOf("open_app", "navigate"), order)
        assertTrue(outcome is RunOutcome.Completed)
        assertEquals(4, events.size)
    }

    @Test fun stopsOnError() = runTest {
        val a = Recorder("open_app") { ToolResult.Error("no app") }
        val b = Recorder("navigate") { ToolResult.Success("b") }
        val outcome = ToolRouter(listOf(a, b), RecordingGate(true)).run(listOf(
            ValidatedAction("open_app", mapOf("app" to "x"), false),
            ValidatedAction("navigate", mapOf("destination" to "y"), false),
        ))
        assertEquals(RunOutcome.Failed("open_app", "no app", listOf("open_app" to ToolResult.Error("no app"))), outcome)
        assertTrue(b.calls.isEmpty())
    }

    @Test fun exceptionsBecomeErrors() = runTest {
        val a = Recorder("open_app") { throw IllegalStateException("boom") }
        val outcome = ToolRouter(listOf(a), RecordingGate(true)).run(listOf(ValidatedAction("open_app", mapOf("app" to "x"), false)))
        assertTrue(outcome is RunOutcome.Failed)
    }

    @Test fun rejectsToolMissingFromRouter() = runTest {
        val outcome = ToolRouter(emptyList(), RecordingGate(true)).run(listOf(ValidatedAction("navigate", mapOf("destination" to "y"), false)))
        assertTrue(outcome is RunOutcome.Failed)
    }

    @Test fun sensitiveToolRunsOnlyAfterYes() = runTest {
        val send = Recorder("share_text") { if (it.isConfirmed()) ToolResult.Success("sent") else ToolResult.RequiresConfirmation("?") }
        val gate = RecordingGate(true)
        val outcome = ToolRouter(listOf(send), gate).run(listOf(ValidatedAction("share_text", mapOf("recipient" to "son", "text" to "hi"), true)))
        assertTrue(outcome is RunOutcome.Completed)
        assertEquals(1, gate.requests.size)
        assertEquals(1, send.calls.size)
        assertTrue(send.calls.single().isConfirmed())
    }

    @Test fun noMeansNothingRuns() = runTest {
        val send = Recorder("share_text") { ToolResult.Success("sent") }
        val outcome = ToolRouter(listOf(send), RecordingGate(false))
            .run(listOf(ValidatedAction("share_text", mapOf("recipient" to "son", "text" to "hi"), true)))
        assertEquals(RunOutcome.Cancelled("share_text"), outcome)
        assertTrue(send.calls.isEmpty())
    }

    @Test fun toolDemandingConfirmationIsAskedEvenIfPolicyDidNot() = runTest {
        val send = Recorder("share_text") { if (it.isConfirmed()) ToolResult.Success("sent") else ToolResult.RequiresConfirmation("sure?") }
        val gate = RecordingGate(true)
        ToolRouter(listOf(send), gate).run(listOf(ValidatedAction("share_text", mapOf("recipient" to "son", "text" to "hi"), false)))
        assertEquals("sure?", gate.requests.single().message)
        assertEquals(2, send.calls.size)
    }

    @Test fun plannerCannotSmuggleConfirmedFlag() = runTest {
        val send = Recorder("share_text") { if (it.isConfirmed()) ToolResult.Success("sent") else ToolResult.RequiresConfirmation("?") }
        val gate = RecordingGate(false)
        val outcome = ToolRouter(listOf(send), gate).run(listOf(
            ValidatedAction("share_text", mapOf("recipient" to "son", "text" to "hi", "_confirmed" to "true"), false),
        ))
        assertTrue(outcome is RunOutcome.Cancelled)
    }
}
