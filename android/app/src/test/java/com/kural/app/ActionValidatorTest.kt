package com.kural.app

import com.kural.app.planner.ActionValidator
import com.kural.app.planner.Plan
import com.kural.app.planner.PlannedAction
import com.kural.app.planner.ValidationResult
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class ActionValidatorTest {
    private val validator = ActionValidator({ setOf("son") })

    private fun plan(vararg actions: PlannedAction) = Plan(actions.toList(), "ok")

    @Test fun acceptsPhotoPlanAndForcesConfirmationOnSend() {
        val result = validator.validate(plan(
            PlannedAction("capture_photo", emptyMap()),
            PlannedAction("send_photo", mapOf("recipient" to "son"), requiresConfirmation = false),
        ))
        result as ValidationResult.Valid
        assertFalse(result.actions[0].requiresConfirmation)
        assertTrue("phone policy overrides the planner", result.actions[1].requiresConfirmation)
    }

    @Test fun rejectsUnknownTool() {
        val result = validator.validate(plan(PlannedAction("run_shell", mapOf("cmd" to "rm -rf /"))))
        assertEquals("unknown_tool:run_shell", (result as ValidationResult.Invalid).reason)
    }

    @Test fun rejectsMissingAndExtraArguments() {
        assertTrue(validator.validate(plan(PlannedAction("navigate", emptyMap()))) is ValidationResult.Invalid)
        assertTrue(validator.validate(plan(PlannedAction("open_app", mapOf("app" to "YouTube", "url" to "http://x"))))
            is ValidationResult.Invalid)
        assertTrue(validator.validate(plan(PlannedAction("navigate", mapOf("destination" to "  "))))
            is ValidationResult.Invalid)
    }

    @Test fun stripsReservedConfirmationKeyFromPlanner() {
        val result = validator.validate(plan(
            PlannedAction("capture_photo", emptyMap()),
            PlannedAction("send_photo", mapOf("recipient" to "son", "_confirmed" to "true")),
        )) as ValidationResult.Valid
        assertEquals(mapOf("recipient" to "son"), result.actions[1].arguments)
    }

    @Test fun rejectsRecipientNotConfigured() {
        val result = validator.validate(plan(
            PlannedAction("capture_photo", emptyMap()),
            PlannedAction("send_photo", mapOf("recipient" to "daughter")),
        ))
        assertTrue((result as ValidationResult.Invalid).reason.startsWith("recipient_not_configured"))
    }

    @Test fun rejectsRawPhoneNumberAsRecipient() {
        val result = validator.validate(plan(PlannedAction("share_text", mapOf("recipient" to "+919876543210", "text" to "hi"))))
        assertTrue((result as ValidationResult.Invalid).reason.startsWith("unknown_relationship"))
    }

    @Test fun rejectsSendPhotoWithoutCapture() {
        val result = validator.validate(plan(PlannedAction("send_photo", mapOf("recipient" to "son"))))
        assertTrue((result as ValidationResult.Invalid).reason.startsWith("send_photo_without_capture"))
    }

    @Test fun rejectsTooManyActions() {
        val many = Array(6) { PlannedAction("navigate", mapOf("destination" to "x")) }
        assertTrue(validator.validate(plan(*many)) is ValidationResult.Invalid)
    }
}
