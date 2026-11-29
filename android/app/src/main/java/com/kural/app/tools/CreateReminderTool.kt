package com.kural.app.tools

import com.kural.app.planner.ToolSpecs
import java.time.LocalDateTime
import java.time.format.DateTimeFormatter

/** Delivers a reminder at a time. Android implementation: [AndroidReminderScheduler]. */
fun interface ReminderScheduler {
    fun schedule(at: LocalDateTime, text: String)
}

class CreateReminderTool(
    private val scheduler: ReminderScheduler,
    private val now: () -> LocalDateTime = { LocalDateTime.now() },
) : PhoneTool {

    override val name = ToolSpecs.CREATE_REMINDER

    override suspend fun execute(arguments: Map<String, String>): ToolResult {
        val current = now()
        val at = ReminderTime.parse(arguments["time"].orEmpty(), current)
            ?: return ToolResult.Error("நேரம் புரியல: ${arguments["time"]}")
        if (!at.isAfter(current)) return ToolResult.Error("அந்த நேரம் ஏற்கனவே போயிடுச்சு.")
        val text = arguments["text"].orEmpty()
        scheduler.schedule(at, text)
        val day = when (at.toLocalDate()) {
            current.toLocalDate() -> "இன்னைக்கு"
            current.toLocalDate().plusDays(1) -> "நாளைக்கு"
            else -> at.format(DateTimeFormatter.ofPattern("d MMM"))
        }
        return ToolResult.Success("$day ${at.format(DateTimeFormatter.ofPattern("h:mm a"))}-க்கு reminder வெச்சுட்டேன்: $text")
    }
}
