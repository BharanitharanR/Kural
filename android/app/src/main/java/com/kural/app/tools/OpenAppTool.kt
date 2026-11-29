package com.kural.app.tools

import com.kural.app.planner.ToolSpecs

/** Finds and opens an installed app by its spoken name. Returns the label opened, or null. */
fun interface AppLauncher {
    fun launch(appName: String): String?
}

class OpenAppTool(private val launcher: AppLauncher) : PhoneTool {
    override val name = ToolSpecs.OPEN_APP

    override suspend fun execute(arguments: Map<String, String>): ToolResult {
        val app = arguments["app"].orEmpty()
        val opened = launcher.launch(app) ?: return ToolResult.Error("$app app இந்த tablet-ல இல்ல.")
        return ToolResult.Success("$opened திறந்துட்டேன்.")
    }
}
