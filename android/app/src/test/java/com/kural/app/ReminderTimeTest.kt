package com.kural.app

import com.kural.app.tools.ReminderTime
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test
import java.time.LocalDateTime

class ReminderTimeTest {
    private val now = LocalDateTime.of(2026, 11, 28, 23, 40)

    @Test fun formats() {
        assertEquals(LocalDateTime.of(2026, 11, 29, 7, 0), ReminderTime.parse("tomorrow 07:00", now))
        assertEquals(LocalDateTime.of(2026, 11, 29, 7, 0), ReminderTime.parse("07:00", now))
        assertEquals(LocalDateTime.of(2026, 11, 28, 23, 50), ReminderTime.parse("23:50", now))
        assertEquals(LocalDateTime.of(2026, 12, 1, 9, 30), ReminderTime.parse("2026-12-01 09:30", now))
        assertEquals(LocalDateTime.of(2026, 12, 1, 9, 30), ReminderTime.parse("2026-12-01T09:30", now))
        assertEquals(now.plusMinutes(10), ReminderTime.parse("in 10 minutes", now))
        assertEquals(now.plusHours(2), ReminderTime.parse("in 2 hours", now))
    }

    @Test fun llmStyleFormats() {
        assertEquals(LocalDateTime.of(2026, 11, 29, 7, 0), ReminderTime.parse("tomorrow 7 AM", now))
        assertEquals(LocalDateTime.of(2026, 11, 29, 19, 30), ReminderTime.parse("tomorrow at 7:30 pm", now))
        assertEquals(LocalDateTime.of(2026, 11, 29, 8, 0), ReminderTime.parse("8am", now))
        assertEquals(LocalDateTime.of(2026, 11, 29, 7, 0), ReminderTime.parse("tomorrow at 07:00", now))
    }

    @Test fun rejectsGarbage() {
        assertNull(ReminderTime.parse("sometime", now))
        assertNull(ReminderTime.parse("25:00", now))
    }
}
