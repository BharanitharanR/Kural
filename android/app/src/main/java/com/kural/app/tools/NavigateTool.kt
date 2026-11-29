package com.kural.app.tools

import com.kural.app.planner.ToolSpecs

/** Shows directions to a place. Returns false if nothing on the device can. */
fun interface Navigator {
    fun navigateTo(destination: String): Boolean
}

class NavigateTool(private val navigator: Navigator) : PhoneTool {
    override val name = ToolSpecs.NAVIGATE

    override suspend fun execute(arguments: Map<String, String>): ToolResult {
        val destination = arguments["destination"].orEmpty()
        if (!navigator.navigateTo(destination)) return ToolResult.Error("Map app எதுவும் இல்ல.")
        return ToolResult.Success("$destination-க்கு வழி காட்டறேன்.")
    }
}
