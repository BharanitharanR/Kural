package com.kural.app

import com.kural.app.network.KuralApi
import com.kural.app.planner.PlannerException
import com.kural.app.planner.RemotePlanner
import kotlinx.coroutines.test.runTest
import okhttp3.mockwebserver.MockResponse
import okhttp3.mockwebserver.MockWebServer
import org.json.JSONObject
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Before
import org.junit.Test
import java.time.OffsetDateTime
import java.time.ZoneOffset

class KuralApiTest {
    private val server = MockWebServer()

    @Before fun start() = server.start()
    @After fun stop() = server.shutdown()

    private fun planner(mock: Boolean = false) = RemotePlanner(
        api = KuralApi({ server.url("/").toString() }),
        relationshipNames = { mapOf("son" to "Bharani") },
        useServerMock = { mock },
        now = { OffsetDateTime.of(2026, 11, 28, 23, 40, 0, 0, ZoneOffset.ofHoursMinutes(5, 30)) },
    )

    @Test fun sendsTextAndNamesOnlyAndParsesPlan() = runTest {
        server.enqueue(MockResponse().setBody("""
            {"actions":[{"tool":"capture_photo","arguments":{},"requires_confirmation":false},
                        {"tool":"send_photo","arguments":{"recipient":"son"},"requires_confirmation":true}],
             "spoken_response":"சரி. Photo எடுக்கிறேன்."}
        """.trimIndent()))
        val outcome = planner(mock = true).plan("Photo eduthu en paiyanukku anuppu")

        val request = server.takeRequest()
        assertEquals("/v1/plan", request.path)
        val body = JSONObject(request.body.readUtf8())
        assertEquals("Photo eduthu en paiyanukku anuppu", body.getString("text"))
        assertEquals("Bharani", body.getJSONObject("relationships").getString("son"))
        assertEquals("ta-IN", body.getString("locale"))
        assertFalse("no phone numbers leave the device", body.toString().contains("phone"))
        assertEquals("mock", body.getString("provider"))
        assertEquals("2026-11-28T23:40:00+05:30", body.getJSONObject("context").getString("now"))

        assertEquals(listOf("capture_photo", "send_photo"), outcome.plan.actions.map { it.tool })
        assertEquals("son", outcome.plan.actions[1].arguments["recipient"])
    }

    @Test fun objectArgumentIsRejected() = runTest {
        server.enqueue(MockResponse().setBody("""{"actions":[{"tool":"open_app","arguments":{"app":{"a":1}}}],"spoken_response":""}"""))
        assertTrue(runCatching { planner().plan("open") }.exceptionOrNull() is PlannerException)
    }

    @Test fun httpErrorIsPlannerException() = runTest {
        server.enqueue(MockResponse().setResponseCode(502).setBody("""{"detail":"bad"}"""))
        assertTrue(runCatching { planner().plan("x") }.exceptionOrNull() is PlannerException)
    }

    @Test fun clarificationIsParsed() = runTest {
        server.enqueue(MockResponse().setBody("""{"actions":[],"spoken_response":"Who?","clarification":"Who is your nephew?"}"""))
        assertEquals("Who is your nephew?", planner().plan("send to nephew").plan.clarification)
    }

    @Test fun health() = runTest {
        server.enqueue(MockResponse().setBody("""{"status":"ok"}"""))
        assertTrue(KuralApi({ server.url("/").toString() }).health())
    }
}
