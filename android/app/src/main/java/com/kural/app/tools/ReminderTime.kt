package com.kural.app.tools

import java.time.LocalDate
import java.time.LocalDateTime
import java.time.LocalTime
import java.time.format.DateTimeFormatter

/** Parses the reminder time formats listed in docs/ANDROID_API_CONTRACT.md. Returns null if unsure. */
object ReminderTime {

    private val CLOCK = Regex("(\\d{1,2}):(\\d{2})")

    fun parse(input: String, now: LocalDateTime): LocalDateTime? {
        val text = input.trim().lowercase()

        // ISO with offset, e.g. 2026-11-29T07:00:00+05:30 → local time on this tablet.
        runCatching { java.time.OffsetDateTime.parse(input.trim()) }.getOrNull()?.let {
            return it.atZoneSameInstant(java.time.ZoneId.systemDefault()).toLocalDateTime()
        }

        // "7 am", "tomorrow at 7:30 pm", "today 6pm"
        Regex("^(today|tomorrow)?\\s*(?:at\\s+)?(\\d{1,2})(?:[:.](\\d{2}))?\\s*(am|pm)$").matchEntire(text)?.let { m ->
            var hour = m.groupValues[2].toInt()
            val minute = m.groupValues[3].ifEmpty { "0" }.toInt()
            if (hour !in 1..12 || minute > 59) return null
            if (m.groupValues[4] == "pm" && hour < 12) hour += 12
            if (m.groupValues[4] == "am" && hour == 12) hour = 0
            val time = LocalTime.of(hour, minute)
            return when (m.groupValues[1]) {
                "tomorrow" -> LocalDateTime.of(now.toLocalDate().plusDays(1), time)
                "today" -> LocalDateTime.of(now.toLocalDate(), time)
                else -> LocalDateTime.of(now.toLocalDate(), time).let { if (it.isAfter(now)) it else it.plusDays(1) }
            }
        }

        Regex("^in\\s+(\\d{1,4})\\s*(minutes?|mins?|hours?|hrs?)$").matchEntire(text)?.let { m ->
            val amount = m.groupValues[1].toLong()
            return if (m.groupValues[2].startsWith("h")) now.plusHours(amount) else now.plusMinutes(amount)
        }

        val absolute = text.uppercase().replace(' ', 'T')
        for (pattern in listOf("yyyy-MM-dd'T'HH:mm", "yyyy-MM-dd'T'HH:mm:ss")) {
            runCatching { LocalDateTime.parse(absolute, DateTimeFormatter.ofPattern(pattern)) }
                .getOrNull()?.let { return it }
        }

        val day: LocalDate? = when {
            text.startsWith("tomorrow") -> now.toLocalDate().plusDays(1)
            text.startsWith("today") -> now.toLocalDate()
            else -> null
        }
        if (day != null && !Regex("^(today|tomorrow)\\s+(at\\s+)?\\d{1,2}:\\d{2}$").matches(text)) return null
        val clock = CLOCK.find(text) ?: return null
        val hour = clock.groupValues[1].toInt()
        val minute = clock.groupValues[2].toInt()
        if (hour > 23 || minute > 59) return null
        val time = LocalTime.of(hour, minute)

        if (day != null) return LocalDateTime.of(day, time)
        if (text != clock.value) return null
        val today = LocalDateTime.of(now.toLocalDate(), time)
        return if (today.isAfter(now)) today else today.plusDays(1)
    }
}
