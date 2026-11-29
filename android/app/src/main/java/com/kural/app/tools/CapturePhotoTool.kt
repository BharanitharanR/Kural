package com.kural.app.tools

import com.kural.app.planner.ToolSpecs

class CapturePhotoTool(
    private val capturer: PhotoCapturer,
    private val session: PhotoSession,
) : PhoneTool {

    override val name = ToolSpecs.CAPTURE_PHOTO

    override suspend fun execute(arguments: Map<String, String>): ToolResult {
        val photo = capturer.capturePhoto()
            ?: return ToolResult.Error("Photo எடுக்கல. மறுபடி முயற்சி பண்ணுங்க.")
        session.lastPhoto = photo
        return ToolResult.Success("Photo எடுத்துட்டேன்.")
    }
}
