package com.kural.app

import com.kural.app.network.PlanResponseParser
import com.kural.app.planner.ActionValidator
import com.kural.app.planner.ValidationResult
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

/** Responses in the shape of the real backend (github.com/BharanitharanR/Kural backend/app/schemas.py). */
class BackendPlanParserTest {
    private val validator = ActionValidator({ setOf("son") })

    @Test fun backendMockPhotoPlanValidates() {
        val plan = PlanResponseParser.parse("""
            {"request_id":"r1","provider":"mock","spoken_response":"I'll take a photo and prepare it to send to your son.",
             "actions":[{"name":"capture_photo","arguments":{"purpose":"photo requested by user"},"requires_confirmation":false},
                        {"name":"send_photo","arguments":{"recipient_relationship":"son","photo_source":"latest_capture"},"requires_confirmation":true}],
             "needs_clarification":false,"clarification_question":null,"safety_notes":[]}
        """.trimIndent())
        assertNull(plan.clarification)
        assertEquals(mapOf<String, String>(), plan.actions[0].arguments)
        assertEquals(mapOf("recipient" to "son"), plan.actions[1].arguments)
        assertTrue(validator.validate(plan) is ValidationResult.Valid)
    }

    @Test fun clarificationFromBackend() {
        val plan = PlanResponseParser.parse("""{"request_id":"r","provider":"mock","spoken_response":"யாருக்கு?","actions":[],
            "needs_clarification":true,"clarification_question":"Who should receive the photo?"}""")
        assertEquals("Who should receive the photo?", plan.clarification)
    }

    @Test fun llmAliasesMapToKuralArguments() {
        val plan = PlanResponseParser.parse("""{"spoken_response":"","actions":[
            {"name":"create_reminder","arguments":{"when":"tomorrow 7 AM","message":"Leave for work"}},
            {"name":"open_app","arguments":{"app_name":"YouTube"}},
            {"name":"navigate","arguments":{"location":"Hyderabad airport"}},
            {"name":"share_text","arguments":{"recipient_relationship":"son","message":"Reaching at 8"}}]}""")
        assertEquals(mapOf("time" to "tomorrow 7 AM", "text" to "Leave for work"), plan.actions[0].arguments)
        assertEquals(mapOf("app" to "YouTube"), plan.actions[1].arguments)
        assertEquals(mapOf("destination" to "Hyderabad airport"), plan.actions[2].arguments)
        assertEquals(mapOf("recipient" to "son", "text" to "Reaching at 8"), plan.actions[3].arguments)
        assertTrue(validator.validate(plan) is ValidationResult.Valid)
    }

    @Test fun unknownExtrasAndOtherPhotoSourcesAreRejected() {
        val extra = PlanResponseParser.parse("""{"spoken_response":"","actions":[{"name":"open_app","arguments":{"app":"x","url":"http://evil"}}]}""")
        assertTrue(validator.validate(extra) is ValidationResult.Invalid)
        val gallery = PlanResponseParser.parse("""{"spoken_response":"","actions":[{"name":"capture_photo","arguments":{}},
            {"name":"send_photo","arguments":{"recipient_relationship":"son","photo_source":"gallery"}}]}""")
        assertTrue(validator.validate(gallery) is ValidationResult.Invalid)
    }

    @Test fun numbersAreTextButObjectsAreMalformed() {
        val plan = PlanResponseParser.parse("""{"spoken_response":"","actions":[{"name":"open_app","arguments":{"app":42}}]}""")
        assertEquals("42", plan.actions[0].arguments["app"])
        assertTrue(runCatching {
            PlanResponseParser.parse("""{"spoken_response":"","actions":[{"name":"open_app","arguments":{"app":{"x":1}}}]}""")
        }.isFailure)
    }
}
