package com.kural.app.tools

import com.kural.app.contacts.ContactResolver
import com.kural.app.planner.ToolSpecs

class SendPhotoTool(
    private val session: PhotoSession,
    private val contacts: ContactResolver,
    private val sharer: Sharer,
) : PhoneTool {

    override val name = ToolSpecs.SEND_PHOTO

    override fun confirmationFor(arguments: Map<String, String>): ConfirmationRequest {
        val contact = contacts.resolve(arguments["recipient"].orEmpty())
        val to = contact?.tamilTo ?: "அவங்களுக்கு"
        val prefix = if (session.lastPhoto != null) "Photo எடுத்துட்டேன். " else ""
        return ConfirmationRequest(
            tool = name,
            message = "$prefix$to அனுப்பட்டுமா?",
            recipientName = contact?.name,
            photoUri = session.lastPhoto?.uri,
        )
    }

    override suspend fun execute(arguments: Map<String, String>): ToolResult {
        if (!arguments.isConfirmed()) return ToolResult.RequiresConfirmation(confirmationFor(arguments).message)
        val photo = session.lastPhoto ?: return ToolResult.Error("அனுப்ப photo இல்ல.")
        val contact = contacts.resolve(arguments["recipient"].orEmpty())
            ?: return ToolResult.Error("யாருக்கு அனுப்பணும்னு தெரியல. Setup-ல contact சேர்த்துடுங்க.")
        sharer.sharePhoto(photo, contact)
        // Honest: Kural has handed it to the share screen; the user still picks the app and presses Send there.
        return ToolResult.Success("${contact.name}-க்கு அனுப்ப share திரை திறந்திருக்கேன். App-ஐ தேர்ந்தெடுங்க.")
    }
}
