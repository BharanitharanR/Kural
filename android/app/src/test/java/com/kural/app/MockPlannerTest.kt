package com.kural.app

import com.kural.app.planner.MockPlanner
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertTrue
import org.junit.Test

class MockPlannerTest {
    private val planner = MockPlanner()

    private fun tools(text: String) = planner.planFor(text).actions.map { it.tool }

    @Test fun tanglishPhotoToSon() {
        val plan = planner.planFor("Kural, photo eduthu en paiyanukku anuppu.")
        assertEquals(listOf("capture_photo", "send_photo"), plan.actions.map { it.tool })
        assertEquals("son", plan.actions[1].arguments["recipient"])
    }

    @Test fun tamilScriptAndEnglishRelationships() {
        assertEquals("son", planner.planFor("போட்டோ எடுத்து என் மகனுக்கு அனுப்பு").actions[1].arguments["recipient"])
        assertEquals("daughter", planner.planFor("Take a photo and send it to my daughter").actions[1].arguments["recipient"])
        assertEquals("mother", planner.planFor("photo eduthu ammavukku anuppu").actions[1].arguments["recipient"])
        assertEquals("father", planner.planFor("send a photo to appa").actions[1].arguments["recipient"])
    }

    @Test fun photoToUnknownPersonAsksWho() {
        val plan = planner.planFor("photo eduthu anuppu")
        assertTrue(plan.actions.isEmpty())
        assertNotNull(plan.clarification)
    }

    @Test fun reminderAndOpenMaps() {
        val plan = planner.planFor("Tomorrow at 7 remind me to leave for work and open Maps.")
        assertEquals(listOf("create_reminder", "open_app"), plan.actions.map { it.tool })
        assertEquals("tomorrow 07:00", plan.actions[0].arguments["time"])
        assertEquals("Leave for work", plan.actions[0].arguments["text"])
        assertEquals("Maps", plan.actions[1].arguments["app"])
    }

    @Test fun navigateAndOpen() {
        assertEquals(listOf("navigate"), tools("Go to Hyderabad airport."))
        assertEquals("Hyderabad airport", planner.planFor("Go to Hyderabad airport.").actions[0].arguments["destination"])
        assertEquals("YouTube", planner.planFor("Open YouTube.").actions[0].arguments["app"])
    }

    @Test fun tellSon() {
        val plan = planner.planFor("Tell my son I'll reach home at 8.")
        assertEquals(listOf("share_text"), plan.actions.map { it.tool })
        assertEquals("I'll reach home at 8", plan.actions[0].arguments["text"])
    }

    @Test fun nonsenseAsksAgain() {
        assertNotNull(planner.planFor("blah blah").clarification)
    }
}
