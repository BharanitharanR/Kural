package com.kural.app.tools

import com.kural.app.contacts.ContactResolver
import com.kural.app.planner.ToolSpecs

class ShareTextTool(
    private val contacts: ContactResolver,
    private val sharer: Sharer,
) : PhoneTool {

    override val name = ToolSpecs.SHARE_TEXT

    override fun confirmationFor(arguments: Map<String, String>): ConfirmationRequest {
        val contact = contacts.resolve(arguments["recipient"].orEmpty())
        return ConfirmationRequest(
            tool = name,
            message = "${contact?.tamilTo ?: "அவங்களுக்கு"} இதை அனுப்பட்டுமா?\n“${arguments["text"].orEmpty()}”",
            recipientName = contact?.name,
        )
    }

    override suspend fun execute(arguments: Map<String, String>): ToolResult {
        if (!arguments.isConfirmed()) return ToolResult.RequiresConfirmation(confirmationFor(arguments).message)
        val text = arguments["text"]?.takeIf { it.isNotBlank() } ?: return ToolResult.Error("Message காலியா இருக்கு.")
        val contact = contacts.resolve(arguments["recipient"].orEmpty())
            ?: return ToolResult.Error("யாருக்கு அனுப்பணும்னு தெரியல. Setup-ல contact சேர்த்துடுங்க.")
        sharer.shareText(text, contact)
        // Honest: Kural has handed it to the share screen; the user still picks the app and presses Send there.
        return ToolResult.Success("${contact.name}-க்கு அனுப்ப share திரை திறந்திருக்கேன். App-ஐ தேர்ந்தெடுங்க.")
    }
}
