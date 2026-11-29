package com.kural.app

import com.kural.app.contacts.ContactResolver
import com.kural.app.contacts.Relationship
import com.kural.app.contacts.RelationshipId
import com.kural.app.contacts.RelationshipStore
import com.kural.app.missions.MissionTracker
import com.kural.app.missions.MissionView
import com.kural.app.network.CallPersonRequest
import com.kural.app.network.HelpRequest
import com.kural.app.network.KuralApi
import com.kural.app.network.MissionException
import com.kural.app.network.MissionService
import com.kural.app.network.MissionStatus
import com.kural.app.network.MissionStep
import com.kural.app.planner.ActionValidator
import com.kural.app.planner.MockPlanner
import com.kural.app.planner.Plan
import com.kural.app.planner.PlannedAction
import com.kural.app.planner.ToolSpecs
import com.kural.app.planner.ValidationResult
import com.kural.app.storage.InMemoryKeyValueStore
import com.kural.app.storage.PreferencesStore
import com.kural.app.tools.CallContactTool
import com.kural.app.tools.RequestHelpTool
import com.kural.app.tools.RunOutcome
import com.kural.app.tools.SetHomeAddressTool
import com.kural.app.tools.ToolRouter
import kotlinx.coroutines.test.advanceTimeBy
import kotlinx.coroutines.test.runCurrent
import kotlinx.coroutines.test.runTest
import okhttp3.mockwebserver.MockResponse
import okhttp3.mockwebserver.MockWebServer
import org.json.JSONObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class FakeMissions(var fail: Boolean = false) : MissionService {
    val help = mutableListOf<HelpRequest>()
    val calls = mutableListOf<CallPersonRequest>()
    val statuses = ArrayDeque<MissionStatus>()
    var polls = 0
    override suspend fun startHelp(request: HelpRequest): MissionStatus {
        if (fail) throw MissionException("down")
        help += request
        return MissionStatus("m1", "searching")
    }
    override suspend fun callPerson(request: CallPersonRequest): MissionStatus {
        if (fail) throw MissionException("down")
        calls += request
        return MissionStatus("m2", "calling")
    }
    override suspend fun status(missionId: String): MissionStatus {
        polls++
        return statuses.removeFirstOrNull() ?: MissionStatus(missionId, "done")
    }
    val choices = mutableListOf<String>()
    override suspend fun choose(missionId: String, choice: String): MissionStatus {
        if (choice == "banana") throw MissionException("HTTP 409")
        choices += choice
        return MissionStatus(missionId, "calling", spokenUpdate = "Far Fixers-ஐ கூப்பிடறேன்.")
    }
}

class HelpMissionsTest {
    private val kv = InMemoryKeyValueStore()
    private val prefs = PreferencesStore(kv)
    private val people = RelationshipStore(InMemoryKeyValueStore())
    private var demo = false
    private val contacts = ContactResolver(people, { demo }, { "Demo contact" })
    private val missions = FakeMissions()
    private val started = mutableListOf<Pair<String, String>>()

    private fun router(yes: Boolean, gate: RecordingGate = RecordingGate(yes)) = gate to ToolRouter(
        listOf(
            SetHomeAddressTool(prefs),
            RequestHelpTool({ prefs.homeAddress }, { missions }, { "ta-IN" }) { s, title -> started += s.missionId to title },
            CallContactTool(contacts, { demo }, { missions }, { "ta-IN" }) { s, title -> started += s.missionId to title },
        ),
        gate,
    )

    private fun validate(vararg actions: PlannedAction) =
        (ActionValidator({ contacts.configuredIds() }).validate(Plan(actions.toList(), "")) as ValidationResult.Valid).actions

    private val help = PlannedAction(ToolSpecs.REQUEST_HELP, mapOf("problem" to "pipe odanjiduchu", "category" to "Plumber"))

    @Test fun helpNeedsHomeAddressFirstAndAsksNothing() = runTest {
        val (gate, r) = router(yes = true)
        val outcome = r.run(validate(help))
        assertTrue(outcome is RunOutcome.Failed)
        assertTrue((outcome as RunOutcome.Failed).message.contains("முகவரி"))
        assertTrue(gate.requests.isEmpty())
        assertTrue(missions.help.isEmpty())
    }

    @Test fun helpIsAlwaysConfirmedThenSentWithAddress() = runTest {
        prefs.homeAddress = "12 Anna Nagar 2nd Street, Chennai"
        val actions = validate(help)
        assertTrue("phone policy confirms even if the planner did not ask", actions.single().requiresConfirmation)

        val (gate, r) = router(yes = true)
        assertTrue(r.run(actions) is RunOutcome.Completed)
        assertEquals("கூப்பிடு", gate.requests.single().confirmLabel)
        val sent = missions.help.single()
        assertEquals("plumber", sent.category)
        assertEquals("12 Anna Nagar 2nd Street, Chennai", sent.address)
        assertEquals(JSONObject(sent.toJson()).getJSONObject("location").getString("address"), sent.address)
        assertEquals("m1", started.single().first)
    }

    @Test fun helpNotSentWhenUserSaysNo() = runTest {
        prefs.homeAddress = "12 Anna Nagar 2nd Street, Chennai"
        val (_, r) = router(yes = false)
        assertTrue(r.run(validate(help)) is RunOutcome.Cancelled)
        assertTrue(missions.help.isEmpty())
    }

    @Test fun unknownCategoryBecomesOtherAndServerDownIsReported() = runTest {
        prefs.homeAddress = "12 Anna Nagar 2nd Street, Chennai"
        missions.fail = true
        val (_, r) = router(yes = true)
        val outcome = r.run(validate(PlannedAction(ToolSpecs.REQUEST_HELP, mapOf("problem" to "door stuck", "category" to "carpenter"))))
        assertTrue(outcome is RunOutcome.Failed)
        assertEquals("other", RequestHelpTool.category(mapOf("category" to "carpenter")))
    }

    @Test fun homeAddressSavedAfterConfirm() = runTest {
        val (gate, r) = router(yes = true)
        r.run(validate(PlannedAction(ToolSpecs.SET_HOME_ADDRESS, mapOf("address" to "12 Anna Nagar 2nd Street, Chennai"))))
        assertTrue(gate.requests.single().message.contains("Anna Nagar"))
        assertEquals("12 Anna Nagar 2nd Street, Chennai", prefs.homeAddress)
    }

    @Test fun callContactSendsNumberOnlyAfterYes() = runTest {
        people.set(RelationshipId.SON, Relationship("Bharani", "+919876543210"))
        val call = PlannedAction(ToolSpecs.CALL_CONTACT, mapOf("recipient" to "son", "purpose" to "tyre puncture"))

        val (_, no) = router(yes = false)
        assertTrue(no.run(validate(call)) is RunOutcome.Cancelled)
        assertTrue(missions.calls.isEmpty())

        val (gate, yes) = router(yes = true)
        assertTrue(yes.run(validate(call)) is RunOutcome.Completed)
        assertTrue(gate.requests.single().message.contains("Bharani"))
        val sent = missions.calls.single()
        assertEquals("+919876543210", sent.phone)
        assertEquals("son", sent.relationship)
        assertEquals("tyre puncture", sent.goal)
    }

    @Test fun callContactRefusesWithoutNumberOrInDemoMode() = runTest {
        people.set(RelationshipId.SON, Relationship("Bharani", null))
        val call = PlannedAction(ToolSpecs.CALL_CONTACT, mapOf("recipient" to "son", "purpose" to "puncture"))
        val (gate, r) = router(yes = true)
        assertTrue(r.run(validate(call)) is RunOutcome.Failed)

        people.set(RelationshipId.SON, Relationship("Bharani", "+919876543210"))
        demo = true
        assertTrue(r.run(validate(call)) is RunOutcome.Failed)
        assertTrue(gate.requests.isEmpty())
        assertTrue(missions.calls.isEmpty())
    }

    @Test fun callContactToUnconfiguredPersonIsRejected() {
        val result = ActionValidator({ contacts.configuredIds() }).validate(
            Plan(listOf(PlannedAction(ToolSpecs.CALL_CONTACT, mapOf("recipient" to "daughter", "purpose" to "x"))), ""),
        )
        assertTrue(result is ValidationResult.Invalid)
    }

    @Test fun missionStatusParsesLeniently() {
        val s = MissionStatus.parse("""{"mission_id":"m9","status":"CALLING","steps":[{"at":"t","text":"Calling Ramesh Electricals"},"Found 3 electricians"],"result_summary":null}""")
        assertEquals("calling", s.status)
        assertEquals(listOf("Calling Ramesh Electricals", "Found 3 electricians"), s.steps.map { it.text })
        assertNull(s.resultSummary)
        assertTrue(runCatching { MissionStatus.parse("""{"status":"done"}""") }.isFailure)
    }

    @Test fun trackerPollsUntilDoneAndSpeaksEachUpdateOnce() = runTest {
        val views = mutableListOf<MissionView?>()
        val spoken = mutableListOf<String>()
        missions.statuses += MissionStatus("m1", "calling", listOf(MissionStep("", "Calling Ramesh")), spokenUpdate = "Ramesh-க்கு call பண்றேன்")
        missions.statuses += MissionStatus("m1", "calling", listOf(MissionStep("", "Calling Ramesh")), spokenUpdate = "Ramesh-க்கு call பண்றேன்")
        missions.statuses += MissionStatus("m1", "done", resultSummary = "Ramesh 4 மணிக்கு வர்றார்")
        val tracker = MissionTracker(backgroundScope, { missions }, { views += it }, { t, _ -> spoken += t }, pollMs = 1_000)

        tracker.track(MissionStatus("m1", "searching", spokenUpdate = "தேடறேன்"), "பிளம்பர் தேடல்")
        advanceTimeBy(10_000)
        runCurrent()

        assertEquals(listOf("தேடறேன்", "Ramesh-க்கு call பண்றேன்", "Ramesh 4 மணிக்கு வர்றார்"), spoken)
        assertEquals(3, missions.polls)
        assertTrue(views.last()!!.finished)
        assertEquals("பிளம்பர் தேடல்", views.last()!!.title)
    }

    @Test fun optionsParseAndChoiceIsSentThenCardMovesOn() = runTest {
        val choosing = MissionStatus.parse("""{"mission_id":"m1","status":"choosing","spoken_update":"3 பேர் கிடைச்சாங்க…",
            "options":[{"index":1,"name":"Near Electricals","distance_m":800,"rating":4.6,"open_now":true},
                       {"index":2,"name":"Far Fixers","distance_m":3200,"rating":null,"open_now":null}]}""")
        assertTrue(choosing.choosing)
        assertEquals("Near Electricals · 800 m · 4.6★ · திறந்திருக்கு", choosing.options[0].label)
        assertEquals("Far Fixers · 3.2 km", choosing.options[1].label)

        val spoken = mutableListOf<Pair<String, Boolean>>()
        val views = mutableListOf<MissionView?>()
        missions.statuses += choosing  // polls keep returning "choosing" until the user picks
        val tracker = MissionTracker(backgroundScope, { missions }, { views += it }, { t, c -> spoken += t to c }, pollMs = 60_000)
        tracker.track(choosing, "எலக்ட்ரீஷியன் தேடல்")
        assertTrue(tracker.awaitingChoice)
        assertEquals(true, spoken.single().second)
        assertEquals(2, views.last()!!.options.size)

        assertTrue(!tracker.choose("banana"))  // backend refused: still choosing, caller asks again
        assertTrue(tracker.awaitingChoice)
        assertTrue(tracker.choose("rendu"))
        assertEquals(listOf("rendu"), missions.choices)
        assertTrue(!tracker.awaitingChoice)
        assertEquals("Far Fixers-ஐ கூப்பிடறேன்." to false, spoken.last())
    }

    @Test fun chooseToolOnlyWorksWhileChoosing() = runTest {
        var waiting = false
        val picks = mutableListOf<String>()
        val tool = com.kural.app.tools.ChooseProviderTool({ waiting }) { picks += it; it != "zzz" }
        assertTrue(tool.execute(mapOf("choice" to "2")) is com.kural.app.tools.ToolResult.Error)
        waiting = true
        assertTrue(tool.execute(mapOf("choice" to "2")) is com.kural.app.tools.ToolResult.Success)
        assertTrue(tool.execute(mapOf("choice" to "zzz")) is com.kural.app.tools.ToolResult.Error)
        assertEquals(listOf("2", "zzz"), picks)
        // Not a sensitive tool: no confirmation card for a pick the user just said.
        val action = ActionValidator({ emptySet() }).validate(
            Plan(listOf(PlannedAction(ToolSpecs.CHOOSE_PROVIDER, mapOf("choice" to "auto"))), ""),
        ) as ValidationResult.Valid
        assertTrue(!action.actions.single().requiresConfirmation)
    }

    @Test fun apiUsesMissionEndpoints() = runTest {
        val server = MockWebServer().apply { start() }
        try {
            val api = KuralApi({ server.url("/").toString() })
            server.enqueue(MockResponse().setBody("""{"mission_id":"m1","status":"searching"}"""))
            server.enqueue(MockResponse().setBody("""{"mission_id":"m1","status":"done","result_summary":"ok"}"""))
            server.enqueue(MockResponse().setResponseCode(500))

            api.missions.startHelp(HelpRequest("current illa", "electrician", "Anna Nagar", "ta-IN"))
            val post = server.takeRequest()
            assertEquals("/v1/missions/help", post.path)
            assertEquals("electrician", JSONObject(post.body.readUtf8()).getString("category"))

            assertEquals("ok", api.missions.status("m1").resultSummary)
            assertEquals("/v1/missions/m1", server.takeRequest().path)

            assertTrue(runCatching { api.missions.callPerson(CallPersonRequest("son", "B", "+919876543210", "g", "ta-IN")) }
                .exceptionOrNull() is MissionException)
            assertEquals("/v1/missions/call-person", server.takeRequest().path)

            server.enqueue(MockResponse().setBody("""{"mission_id":"m1","status":"calling"}"""))
            api.missions.choose("m1", "2")
            val pick = server.takeRequest()
            assertEquals("/v1/missions/m1/choice", pick.path)
            assertEquals("2", JSONObject(pick.body.readUtf8()).getString("choice"))
        } finally {
            server.shutdown()
        }
    }

    @Test fun mockPlannerUnderstandsHelpPhrases() {
        val planner = MockPlanner()
        val pipe = planner.planFor("Kural, pipe odanjiduchu").actions.single()
        assertEquals(ToolSpecs.REQUEST_HELP, pipe.tool)
        assertEquals("plumber", pipe.arguments["category"])

        assertEquals("electrician", planner.planFor("current illa, fan work aagala").actions.single().arguments["category"])

        val son = planner.planFor("en paiyanukku call pannu, tyre puncture aayiduchu").actions.single()
        assertEquals(ToolSpecs.CALL_CONTACT, son.tool)
        assertEquals("son", son.arguments["recipient"])

        // The original demo phrase is unchanged.
        assertEquals(ToolSpecs.CAPTURE_PHOTO, planner.planFor("Kural, photo eduthu en paiyanukku anuppu").actions.first().tool)
    }
}

class SessionIdTest {
    @Test fun sessionIdIsStableAndSentWithRequests() {
        val prefs = com.kural.app.storage.PreferencesStore(com.kural.app.storage.InMemoryKeyValueStore())
        val id = prefs.sessionId
        org.junit.Assert.assertEquals(id, prefs.sessionId)
        val plan = org.json.JSONObject(com.kural.app.network.PlanRequest("hi", emptyMap(), "now", sessionId = id).toJson())
        org.junit.Assert.assertEquals(id, plan.getString("session_id"))
        val help = org.json.JSONObject(com.kural.app.network.HelpRequest("fan", "electrician", "addr", "ta-IN", id).toJson())
        org.junit.Assert.assertEquals(id, help.getString("session_id"))
        val noId = org.json.JSONObject(com.kural.app.network.HelpRequest("fan", "electrician", "addr", "ta-IN").toJson())
        org.junit.Assert.assertTrue(!noId.has("session_id"))
    }
}
